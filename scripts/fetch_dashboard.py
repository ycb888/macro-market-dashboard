#!/usr/bin/env python3
"""Refresh market and macro series, keeping a separate success clock per series."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import UTC, datetime, timedelta
import gzip
import io
import json
import math
from pathlib import Path
import sys
from time import sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo


OUTPUT = Path(__file__).resolve().parents[1] / "data" / "market_dashboard.json"
FRED = {
    "sp500": ("SP500", "标普 500", "index", "daily"),
    "nasdaq": ("NASDAQCOM", "纳斯达克综合", "index", "daily"),
    "vix": ("VIXCLS", "VIX 波动率", "points", "daily"),
    "ust2y": ("DGS2", "美国 2 年期国债收益率", "rate", "daily"),
    "real10y": ("DFII10", "美国 10 年期实际收益率", "rate", "daily"),
    "yield_curve": ("T10Y2Y", "美债 10 年－2 年利差", "rate", "daily"),
    "hy_oas": ("BAMLH0A0HYM2", "美国高收益债 OAS", "rate", "daily"),
    "brent": ("DCOILBRENTEU", "布伦特现货", "oil", "daily"),
    "wti": ("DCOILWTICO", "WTI 现货", "oil", "daily"),
    "dollar": ("DTWEXBGS", "美联储广义美元指数", "index", "daily"),
    "nfci": ("NFCI", "芝加哥联储金融状况指数", "decimal", "weekly"),
    "cpi": ("CPIAUCSL", "美国 CPI 同比", "growth", "monthly"),
    "core_pce": ("PCEPILFE", "美国核心 PCE 同比", "growth", "monthly"),
    "unemployment": ("UNRATE", "美国失业率", "growth", "monthly"),
    "claims": ("ICSA", "美国初请失业金人数", "people", "weekly"),
    "us_cli": ("USALOLITOAASTSAM", "美国 OECD 领先指标", "points", "monthly"),
    "china_cli": ("CHNLOLITOAASTSAM", "中国 OECD 领先指标", "points", "monthly"),
    "japan_cli": ("JPNLOLITOAASTSAM", "日本 OECD 领先指标", "points", "monthly"),
}
QUOTES = {
    "shanghai": ("000001.SS", "上证综指"),
    "hang_seng": ("^HSI", "恒生指数"),
    "nikkei": ("^N225", "日经 225"),
    "eurostoxx": ("^STOXX50E", "欧洲斯托克 50"),
}
QUOTE_FALLBACKS = {"sp500": "^GSPC", "nasdaq": "^IXIC", "vix": "^VIX"}
TREASURY_FALLBACKS = ("ust2y", "real10y", "yield_curve")
MAX_BYTES = 2_000_000


def observation_limit(key, frequency):
    if key in ("brent", "wti"):
        return 10
    return {"daily": 5, "weekly": 16, "monthly": 85}[frequency]


def download(url, *, attempts=1, timeout=12):
    request = Request(url, headers={"User-Agent": "MacroMarketDashboard/1.0", "Accept-Encoding": "identity"})
    for attempt in range(attempts):
        try:
            with urlopen(request, timeout=timeout) as response:
                data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("response exceeds size limit")
            return gzip.decompress(data) if data.startswith(b"\x1f\x8b") else data
        except OSError as exc:
            retryable = not isinstance(exc, HTTPError) or exc.code in {408, 429, 500, 502, 503, 504}
            if not retryable or attempt + 1 == attempts:
                raise
            sleep(.8 * (attempt + 1))
    raise AssertionError("attempts must be positive")


def read_fred(series, start, *, attempts=1, archive=False):
    service = "alfred" if archive else "fred"
    url = f"https://{service}.stlouisfed.org/graph/{service}graph.csv?" + urlencode({
        "id": ",".join(series), "cosd": start.isoformat(),
    })
    payload = download(url, attempts=attempts, timeout=16 if len(series) == 1 else 9)
    if payload.startswith(b"PK"):
        with ZipFile(io.BytesIO(payload)) as archive:
            files = [archive.read(entry) for entry in archive.infolist()
                     if entry.filename.endswith(".csv") and entry.file_size <= MAX_BYTES]
    else:
        files = [payload]

    histories = {key: {} for key in series}
    for file in files:
        reader = csv.DictReader(io.StringIO(file.decode("utf-8-sig")))
        columns = {
            key: max((name for name in reader.fieldnames or [] if name.startswith(f"{key}_")), default=key)
            if archive else key for key in series
        }
        for row in reader:
            day = row.get("observation_date") or row.get("DATE")
            if not day:
                continue
            for key in series:
                try:
                    value = float(row.get(columns[key], ""))
                except (ValueError, TypeError):
                    continue
                if math.isfinite(value):
                    histories[key][day] = value
    return histories


def read_quote(code, adjusted, now):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(code, safe='')}?range=1y&interval=1d"
    entry = json.loads(download(url, attempts=2))["chart"]["result"][0]
    meta = entry["meta"]
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    periods = meta.get("currentTradingPeriod", {}).get("regular", {})
    # A bar for an open session is provisional. Drop it until the scheduled close.
    cutoff = periods.get("start", 0) if now.timestamp() < periods.get("end", 0) else float("inf")
    indicators = entry["indicators"]
    values = indicators["adjclose"][0]["adjclose"] if adjusted else indicators["quote"][0]["close"]
    return {
        datetime.fromtimestamp(stamp, zone).date().isoformat(): round(value, 6)
        for stamp, value in zip(entry["timestamp"], values)
        if stamp < cutoff and isinstance(value, (int, float)) and math.isfinite(value)
    }


def read_treasury(now, real=False):
    rate_type = "daily_treasury_real_yield_curve" if real else "daily_treasury_yield_curve"
    data = {"ust2y": {}, "yield_curve": {}, "real10y": {}}
    paths = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
    for year in (now.year, now.year - 1):
        url = f"{paths}/daily-treasury-rates.csv/{year}/all?" + urlencode({
            "type": rate_type, "field_tdr_date_value": year, "_format": "csv",
        })
        try:
            payload = download(url, attempts=2)
        except OSError:
            if year == now.year:
                raise
            continue
        for row in csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))):
            try:
                day = datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
                ten_year = float(row["10 Yr"])
                if real:
                    data["real10y"][day] = ten_year
                else:
                    two_year = float(row["2 Yr"])
                    data["ust2y"][day] = two_year
                    data["yield_curve"][day] = round(ten_year - two_year, 2)
            except (KeyError, ValueError, TypeError):
                continue
    return data


def yoy(history):
    result = {}
    for day, value in history.items():
        prior = history.get(f"{int(day[:4]) - 1}{day[4:]}")
        if prior:
            result[day] = round((value / prior - 1) * 100, 4)
    return result


def breadth(rsp, spy):
    ratios = [(day, rsp[day] / spy[day]) for day in sorted(rsp.keys() & spy.keys()) if rsp[day] > 0 and spy[day] > 0]
    return {day: round((value / ratios[index - 20][1] - 1) * 100, 4)
            for index, (day, value) in enumerate(ratios) if index >= 20}


def record(key, label, kind, frequency, source, url, history):
    observations = [[day, value] for day, value in sorted(history.items())]
    return {
        "label": label, "kind": kind, "frequency": frequency, "source": source,
        "url": url, "stale_after_days": observation_limit(key, frequency), "history": observations[-300:],
    }


def safe_get(future, label):
    try:
        return future.result()
    except (OSError, ValueError, KeyError, TypeError, IndexError, EOFError, BadZipFile) as exc:
        print(f"{label}: {exc}", file=sys.stderr)
        return {}


def due(prior, now, min_hours):
    if not min_hours:
        return True
    if prior.get("fetch_status") in {"retained", "fallback"}:
        stamp = prior.get("last_attempt_at")
        return not stamp or now - datetime.fromisoformat(stamp) >= timedelta(minutes=15)
    stamp = prior.get("last_success_at")
    return not stamp or now - datetime.fromisoformat(stamp) >= timedelta(hours=min_hours)


def later_history(primary, alternative):
    return alternative if max(alternative, default="") > max(primary, default="") else primary


def fetch_fred(keys, previous, now, pool):
    start = now.date() - timedelta(days=820)
    groups = [
        [FRED[key][0] for key in keys if (FRED[key][3] == "daily") == daily]
        for daily in (True, False)
    ]
    requests = [(group, pool.submit(read_fred, group, start)) for group in groups if group]
    histories = {}
    for group, future in requests:
        histories.update(safe_get(future, f"FRED batch ({len(group)} series)"))

    retries = {}
    for key in keys:
        code = FRED[key][0]
        old = previous.get(key, {}).get("history", [])
        cutoff = (now.date() - timedelta(days=observation_limit(key, FRED[key][3]))).isoformat()
        if old:
            cutoff = max(cutoff, old[-1][0])
        if max(histories.get(code, {}), default="") < cutoff:
            retries[code] = pool.submit(read_fred, [code], start, attempts=2)
    for code, future in retries.items():
        tried = safe_get(future, f"FRED {code}").get(code, {})
        histories[code] = later_history(histories.get(code, {}), tried)
    return histories


def collect_series(keys, previous, now):
    result = {}
    fred_keys = [key for key in keys if key in FRED]
    with ThreadPoolExecutor(max_workers=8) as pool:
        quote_jobs = {key: pool.submit(read_quote, QUOTES[key][0], False, now) for key in keys if key in QUOTES}
        if "breadth" in keys:
            quote_jobs.update({key: pool.submit(read_quote, key.upper(), True, now) for key in ("rsp", "spy")})
        histories = fetch_fred(fred_keys, previous, now, pool)
        quotes = {key: safe_get(future, key) for key, future in quote_jobs.items()}

        failed = []
        for key in fred_keys:
            code, label, kind, frequency = FRED[key]
            history = histories.get(code, {})
            if key in ("cpi", "core_pce"):
                history = yoy(history)
            old = previous.get(key, {}).get("history", [])
            old_day = old[-1][0] if old else ""
            max_age = observation_limit(key, frequency)
            if history:
                result[key] = record(key, label, kind, frequency, "FRED", f"https://fred.stlouisfed.org/series/{code}", history)
            if max(history, default="") < max(old_day, (now.date() - timedelta(days=max_age)).isoformat()):
                failed.append(key)
        fallback_quote_jobs = {key: pool.submit(read_quote, QUOTE_FALLBACKS[key], False, now)
                               for key in failed if key in QUOTE_FALLBACKS}
        treasury = pool.submit(read_treasury, now) if any(key in failed for key in ("ust2y", "yield_curve")) else None
        treasury_real = pool.submit(read_treasury, now, True) if "real10y" in failed else None
        archived = {key: pool.submit(read_fred, [FRED[key][0]], now.date() - timedelta(days=820), archive=True)
                    for key in failed if key not in QUOTE_FALLBACKS}

        for key, future in archived.items():
            code, label, kind, frequency = FRED[key]
            history = safe_get(future, f"ALFRED fallback {code}").get(code, {})
            if key in ("cpi", "core_pce"):
                history = yoy(history)
            if history and max(history) > result.get(key, {}).get("history", [["", 0]])[-1][0]:
                result[key] = record(key, label, kind, frequency, "ALFRED · St. Louis Fed",
                                     f"https://alfred.stlouisfed.org/series?seid={code}", history)

        for key, future in fallback_quote_jobs.items():
            history = safe_get(future, f"Yahoo Finance fallback {key}")
            if history and max(history) > result.get(key, {}).get("history", [["", 0]])[-1][0]:
                _, label, kind, frequency = FRED[key]
                code = quote(QUOTE_FALLBACKS[key], safe="")
                result[key] = record(key, label, kind, frequency, "Yahoo Finance", f"https://finance.yahoo.com/quote/{code}/", history)

        rates = safe_get(treasury, "U.S. Treasury") if treasury else {}
        real_rates = safe_get(treasury_real, "U.S. Treasury real yields") if treasury_real else {}
        for key in failed:
            data = real_rates if key == "real10y" else rates
            history = data.get(key, {})
            if key in TREASURY_FALLBACKS and history and max(history) > result.get(key, {}).get("history", [["", 0]])[-1][0]:
                _, label, kind, frequency = FRED[key]
                url = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
                result[key] = record(key, label, kind, frequency, "U.S. Treasury", url, history)

    for key, (code, label) in QUOTES.items():
        if quotes.get(key):
            result[key] = record(key, label, "index", "daily", "Yahoo Finance",
                                 f"https://finance.yahoo.com/quote/{quote(code, safe='')}/", quotes[key])
    relative = breadth(quotes.get("rsp", {}), quotes.get("spy", {}))
    if relative:
        result["breadth"] = record("breadth", "标普等权相对强弱 · 20 日", "growth", "daily",
                                   "Yahoo Finance · RSP 与 SPY 复权收盘", "https://finance.yahoo.com/quote/RSP/", relative)
    return result


def update_series(previous, keys, fetched, now):
    series = dict(previous)
    accepted = 0
    stamp = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    for key in keys:
        prior = previous.get(key, {})
        candidate = fetched.get(key)
        old = prior.get("history", [])
        incoming = candidate["history"] if candidate else []
        if not incoming or (old and old[-1][0] > incoming[-1][0]):
            if prior:
                series[key] = {**prior, "fetch_status": "retained", "last_attempt_at": stamp}
            continue

        primary = key not in FRED or candidate["source"] == "FRED"
        if candidate["source"] == prior.get("source"):
            candidate["history"] = sorted((dict(old) | dict(incoming)).items())[-300:]
        series[key] = {
            **candidate, "fetch_status": "ok" if primary else "fallback", "last_attempt_at": stamp,
            "last_success_at": stamp,
        }
        accepted += 1
    return series, accepted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--min-hours", type=float, default=0)
    args = parser.parse_args()
    previous = json.loads(args.output.read_text(encoding="utf-8")) if args.output.is_file() else {}
    known = previous.get("series", {})
    now = datetime.now(UTC)
    keys = [key for key in (*FRED, *QUOTES, "breadth") if due(known.get(key, {}), now, args.min_hours)]
    if not keys:
        print("Each series is within its own refresh interval.")
        return 0

    fetched = collect_series(keys, known, now)
    series, accepted = update_series(known, keys, fetched, now)
    if not series:
        print("No valid observations were available.", file=sys.stderr)
        return 1

    stamp = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    snapshot = {
        "collected_at": stamp if accepted else previous["collected_at"],
        "checked_at": stamp,
        "series": series,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(".tmp")
    temp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(args.output)
    print(f"Refreshed {accepted}/{len(keys)} due series; retained {len(keys) - accepted} after a failed or older response.")
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
