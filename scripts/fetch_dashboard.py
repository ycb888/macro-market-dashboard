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
import re
import subprocess
import sys
from time import sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from economic_calendar import refresh_calendar


OUTPUT = Path(__file__).resolve().parents[1] / "data" / "market_dashboard.json"
FRED = {
    "sp500": ("SP500", "标普 500", "index", "daily"),
    "nasdaq": ("NASDAQCOM", "纳斯达克综合", "index", "daily"),
    "vix": ("VIXCLS", "VIX 波动率", "points", "daily"),
    "ust2y": ("DGS2", "美国 2 年期国债收益率", "rate", "daily"),
    "ust10y": ("DGS10", "10 年期美债收益率", "rate", "daily"),
    "breakeven": ("T10YIE", "10 年期盈亏平衡通胀率", "rate", "daily"),
    "real10y": ("DFII10", "美国 10 年期实际收益率", "rate", "daily"),
    "yield_curve": ("T10Y2Y", "美债 10 年－2 年利差", "rate", "daily"),
    "ig_oas": ("BAMLC0A0CM", "投资级债 OAS", "rate", "daily"),
    "fed_lower": ("DFEDTARL", "联邦基金目标下限", "rate", "daily"),
    "fed_upper": ("DFEDTARU", "联邦基金目标上限", "rate", "daily"),
    "fed_assets": ("WALCL", "美联储总资产", "balance", "weekly"),
    "tga": ("WDTGAL", "财政部一般账户 TGA", "balance", "weekly"),
    "rrp": ("RRPONTSYD", "隔夜逆回购 ON RRP", "balance", "daily"),
    "hy_oas": ("BAMLH0A0HYM2", "美国高收益债 OAS", "rate", "daily"),
    "brent": ("DCOILBRENTEU", "布伦特现货", "oil", "daily"),
    "wti": ("DCOILWTICO", "WTI 现货", "oil", "daily"),
    "dollar": ("DTWEXBGS", "美联储广义美元指数", "index", "daily"),
    "nfci": ("NFCI", "芝加哥联储金融状况指数", "decimal", "weekly"),
    "cpi": ("CPIAUCNS", "CPI 同比 · 未季调", "growth", "monthly"),
    "cpi_mom": ("CPIAUCSL", "CPI 环比 · 季调", "growth", "monthly"),
    "core_cpi": ("CPILFENS", "核心 CPI 同比 · 未季调", "growth", "monthly"),
    "core_cpi_mom": ("CPILFESL", "核心 CPI 环比 · 季调", "growth", "monthly"),
    "ppi": ("PPIFIS", "最终需求 PPI 环比 · 季调", "growth", "monthly"),
    "payroll": ("PAYEMS", "新增非农就业 · 季调", "people", "monthly"),
    "core_pce": ("PCEPILFE", "美国核心 PCE 同比", "growth", "monthly"),
    "unemployment": ("UNRATE", "美国失业率", "growth", "monthly"),
    "claims": ("ICSA", "美国初请失业金人数", "people", "weekly"),
    "us_cli": ("USALOLITOAASTSAM", "美国 OECD 领先指标", "points", "monthly"),
    "china_cli": ("CHNLOLITOAASTSAM", "中国 OECD 领先指标", "points", "monthly"),
    "japan_cli": ("JPNLOLITOAASTSAM", "日本 OECD 领先指标", "points", "monthly"),
}
QUOTES = {
    "gold": ("GC=F", "黄金期货"),
    "copper": ("HG=F", "铜期货"),
    "wti_future": ("CL=F", "WTI 原油期货"),
    "brent_future": ("BZ=F", "布伦特期货"),
    "move": ("^MOVE", "MOVE 美债波动率"),
    "jpy": ("JPY=X", "美元兑日元"),
    "cny": ("CNY=X", "美元兑人民币"),
    "shanghai": ("000001.SS", "上证综指"),
    "hang_seng": ("^HSI", "恒生指数"),
    "nikkei": ("^N225", "日经 225"),
    "eurostoxx": ("^STOXX50E", "欧洲斯托克 50"),
}
QUOTE_FALLBACKS = {"sp500": "^GSPC", "nasdaq": "^IXIC", "vix": "^VIX"}
QUOTE_KINDS = {"gold": "gold", "copper": "copper", "wti_future": "oil", "brent_future": "oil",
               "move": "points", "jpy": "fx", "cny": "fx"}
TREASURY_FALLBACKS = ("ust2y", "ust10y", "real10y", "yield_curve")
STATE_STREET = "https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy"
MAX_HISTORY = 650
MAX_BYTES = 2_000_000


def observation_limit(key, frequency):
    if key in ("brent", "wti"):
        return 4
    return {"daily": 4, "weekly": 14, "monthly": 85}[frequency]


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


def read_fred_table(code, start):
    """FRED also publishes observations independently of the graph CSV endpoint."""
    url = f"https://fred.stlouisfed.org/data/{code}"
    # curl supports HTTP/2 on the hosted runners. Keep the same size and time bounds.
    response = subprocess.run(
        ["curl", "--disable", "--fail", "--silent", "--show-error", "--proto", "=https",
         "--connect-timeout", "5", "--max-time", "12", "--max-filesize", str(MAX_BYTES), url],
        capture_output=True, timeout=15, check=True,
    )
    if len(response.stdout) > MAX_BYTES:
        raise ValueError("oversize FRED table")
    page = response.stdout.decode("utf-8")
    header, _, table = page.partition('<table id="data-table-observations"')
    if not table or not re.search(r"Series ID</th>\s*<td>" + re.escape(code) + r"</td>", header):
        raise ValueError("unexpected FRED table or series ID")
    # Longer series have a second, compact block after the first 1,000 rows.
    rows, _, rest = table.partition("</table>")
    extra = rest.partition('<div id="extra-rows">')[2].partition("</div>")[0]
    pairs = re.findall(r"<th[^>]*>(\d{4}-\d\d-\d\d)</th>\s*<td[^>]*>\s*([-.\d]+)\s*</td>", rows)
    pairs.extend(re.findall(r"#(\d{4}-\d\d-\d\d)\|\s*([-.\d]+)(?=\s|$)", extra))
    history = {}
    first = start.isoformat()
    for day, raw in pairs:
        if day >= first and raw != ".":
            value = float(raw)
            if math.isfinite(value):
                history[datetime.fromisoformat(day).date().isoformat()] = value
    if not history:
        raise ValueError("no valid FRED table observations in range")
    return history


def retry_fred(code, start, cutoff):
    try:
        table = read_fred_table(code, start)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"FRED table {code}: {exc}", file=sys.stderr)
        table = {}
    if max(table, default="") >= cutoff:
        return table
    try:
        return later_history(table, read_fred([code], start).get(code, {}))
    except (OSError, ValueError, EOFError, BadZipFile) as exc:
        print(f"FRED CSV {code}: {exc}", file=sys.stderr)
        return table


def read_quote(code, adjusted, now):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(code, safe='')}?range=2y&interval=1d"
    entry = json.loads(download(url, attempts=2))["chart"]["result"][0]
    meta = entry["meta"]
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    periods = meta.get("currentTradingPeriod", {}).get("regular", {})
    # A bar for an open session is provisional. Drop it until the scheduled close.
    cutoff = periods.get("start", 0) if now.timestamp() < periods.get("end", 0) else float("inf")
    indicators = entry["indicators"]
    values = indicators["adjclose"][0]["adjclose"] if adjusted else indicators["quote"][0]["close"]
    history = {
        datetime.fromtimestamp(stamp, zone).date().isoformat(): round(value, 6)
        for stamp, value in zip(entry["timestamp"], values)
        if stamp < cutoff and isinstance(value, (int, float)) and math.isfinite(value)
    }

    # Some markets publish the final regular quote before filling the daily bar.
    last_trade = meta.get("regularMarketTime")
    last_price = meta.get("regularMarketPrice")
    if (not adjusted and meta.get("instrumentType") == "INDEX" and last_trade
            and last_trade < cutoff and isinstance(last_price, (float, int)) and math.isfinite(last_price)):
        history.setdefault(datetime.fromtimestamp(last_trade, zone).date().isoformat(), round(last_price, 6))
    return history


def read_treasury(now, real=False):
    rate_type = "daily_treasury_real_yield_curve" if real else "daily_treasury_yield_curve"
    data = {key: {} for key in TREASURY_FALLBACKS}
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
                    data["ust10y"][day] = ten_year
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


def transform(key, history):
    if key in ("cpi", "core_cpi", "core_pce"):
        return yoy(history)
    if key in ("cpi_mom", "core_cpi_mom", "ppi", "payroll"):
        changes = {}
        for day, value in history.items():
            prior_day = (datetime.fromisoformat(day) - timedelta(days=1)).replace(day=1)
            prior = history.get(prior_day.date().isoformat())
            if prior:
                change = (value - prior) * 1000 if key == "payroll" else (value / prior - 1) * 100
                changes[day] = round(change, 4)
        return changes
    # All balance sheet amounts are displayed in hundreds of millions of USD.
    if key in ("fed_assets", "tga", "rrp"):
        scale = 10 if key == "rrp" else .01
        return {day: round(value * scale, 4) for day, value in history.items()}
    return history


def read_forward_pe():
    page = download(STATE_STREET).decode("utf-8")
    block = page.partition("Index Characteristics")[2].partition("</table>")[0]
    text = " ".join(re.sub(r"<[^>]*>", " ", block).split())
    stamp = re.search(r"as of ([A-Za-z]{3} \d{1,2} \d{4})", text)
    price = re.search(r"Price/Earnings Ratio FY1 ([\d.]+)", text)
    if not stamp or not price:
        return {}
    day = datetime.strptime(stamp[1], "%b %d %Y").date().isoformat()
    return {day: float(price[1])}


def breadth(rsp, spy):
    ratios = [(day, rsp[day] / spy[day]) for day in sorted(rsp.keys() & spy.keys()) if rsp[day] > 0 and spy[day] > 0]
    return {day: round((value / ratios[index - 20][1] - 1) * 100, 4)
            for index, (day, value) in enumerate(ratios) if index >= 20}


def record(key, label, kind, frequency, source, url, history):
    observations = [[day, value] for day, value in sorted(history.items())]
    return {
        "label": label, "kind": kind, "frequency": frequency, "source": source,
        "url": url, "stale_after_days": observation_limit(key, frequency), "history": observations[-MAX_HISTORY:],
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


def overdue_fred(series, now):
    """Select the series that need a second runner, using the last successful fetch."""
    keys = []
    for key, item in series.items():
        if key not in FRED or not item.get("source", "").upper().startswith(("FRED", "ALFRED")):
            continue
        stamp = item.get("last_success_at")
        limit = timedelta(minutes=60) if item.get("fetch_status") == "retained" else timedelta(hours=13)
        if not stamp or now - datetime.fromisoformat(stamp) > limit:
            keys.append(key)
    return keys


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
            retries[code] = pool.submit(retry_fred, code, start, cutoff)
    for code, future in retries.items():
        tried = safe_get(future, f"FRED {code}")
        histories[code] = later_history(histories.get(code, {}), tried)
    return histories


def collect_series(keys, previous, now):
    result = {}
    fred_keys = [key for key in keys if key in FRED]
    with ThreadPoolExecutor(max_workers=8) as pool:
        quote_jobs = {key: pool.submit(read_quote, QUOTES[key][0], False, now) for key in keys if key in QUOTES}
        if "breadth" in keys:
            quote_jobs.update({key: pool.submit(read_quote, key.upper(), True, now) for key in ("rsp", "spy")})
        valuation = pool.submit(read_forward_pe) if "forward_pe" in keys else None
        histories = fetch_fred(fred_keys, previous, now, pool)
        quotes = {key: safe_get(future, key) for key, future in quote_jobs.items()}

        failed = []
        for key in fred_keys:
            code, label, kind, frequency = FRED[key]
            history = transform(key, histories.get(code, {}))
            old = previous.get(key, {}).get("history", [])
            old_day = old[-1][0] if old else ""
            max_age = observation_limit(key, frequency)
            if history:
                result[key] = record(key, label, kind, frequency, "FRED", f"https://fred.stlouisfed.org/series/{code}", history)
            if max(history, default="") < max(old_day, (now.date() - timedelta(days=max_age)).isoformat()):
                failed.append(key)
        fallback_quote_jobs = {key: pool.submit(read_quote, QUOTE_FALLBACKS[key], False, now)
                               for key in failed if key in QUOTE_FALLBACKS}
        # Treasury can publish a new close before FRED, even for a current series.
        treasury_keys = set(fred_keys).intersection(TREASURY_FALLBACKS)
        treasury = pool.submit(read_treasury, now) if treasury_keys - {"real10y"} else None
        treasury_real = pool.submit(read_treasury, now, True) if "real10y" in treasury_keys else None
        archived = {key: pool.submit(read_fred, [FRED[key][0]], now.date() - timedelta(days=820), archive=True)
                    for key in failed if key not in QUOTE_FALLBACKS}

        for key, future in archived.items():
            code, label, kind, frequency = FRED[key]
            history = safe_get(future, f"ALFRED fallback {code}").get(code, {})
            history = transform(key, history)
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
        for key in treasury_keys:
            data = real_rates if key == "real10y" else rates
            history = data.get(key, {})
            if history and max(history) > result.get(key, {}).get("history", [["", 0]])[-1][0]:
                _, label, kind, frequency = FRED[key]
                url = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
                result[key] = record(key, label, kind, frequency, "U.S. Treasury", url, history)

    if valuation:
        history = safe_get(valuation, "State Street")
        if history:
            result["forward_pe"] = record("forward_pe", "标普 500 远期市盈率 · FY1", "pe", "daily",
                                          "State Street · S&P 500 Index", STATE_STREET, history)
    for key, (code, label) in QUOTES.items():
        if quotes.get(key):
            result[key] = record(key, label, QUOTE_KINDS.get(key, "index"), "daily", "Yahoo Finance",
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
        if candidate["source"] == prior.get("source") and candidate["url"] == prior.get("url"):
            candidate["history"] = sorted((dict(old) | dict(incoming)).items())[-MAX_HISTORY:]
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
    parser.add_argument("--overdue-only", action="store_true",
                        help="Only retry overdue FRED/ALFRED series in the latest snapshot")
    args = parser.parse_args()
    previous = json.loads(args.output.read_text(encoding="utf-8")) if args.output.is_file() else {}
    known = previous.get("series", {})
    now = datetime.now(UTC)
    calendar = previous.get("calendar", {})
    if args.overdue_only:
        keys = overdue_fred(known, now)
        if not keys:
            print("No overdue FRED or ALFRED series remain.")
            return 0
        print("Retrying on a separate runner:", ", ".join(keys))
    else:
        keys = []
        for key in (*FRED, *QUOTES, "breadth", "forward_pe"):
            prior = known.get(key, {})
            interval = min(args.min_hours, 2) if key in QUOTES or key == "breadth" else args.min_hours
            if due(prior, now, interval) or (key == "cpi" and "CPIAUCNS" not in prior.get("url", "")):
                keys.append(key)
        calendar = refresh_calendar(calendar, now, download)
    if not keys and calendar == previous.get("calendar"):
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
        "calendar": calendar,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(".tmp")
    temp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(args.output)
    print(f"Refreshed {accepted}/{len(keys)} due series; retained {len(keys) - accepted} after a failed or older response.")
    return 0 if accepted or not keys else 1


if __name__ == "__main__":
    sys.exit(main())
