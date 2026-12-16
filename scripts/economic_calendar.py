"""Public US release calendar. Store each release with the forecast available before it."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import re
import sys
from zoneinfo import ZoneInfo


EASTERN = ZoneInfo("America/New_York")
MARKETWATCH = "https://www.marketwatch.com/economy-politics/calendar"
TREASURY = "https://www.treasurydirect.gov/TA_WS/securities/announced"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
BLS = "https://www.bls.gov/schedule/news_release/bls.ics"
REPORTS = {
    "Empire State Manufacturing Survey": "纽约联储制造业指数",
    "PPI": "PPI 环比", "PPI,Y/Y%": "PPI 同比", "Ex-Food & Energy PPI, M/M%": "核心 PPI 环比",
    "Retail Sales": "零售销售环比", "Industrial Production, M/M%": "工业产出环比",
    "Capacity Utilization %": "产能利用率", "US Flash Manufacturing PMI": "制造业 PMI 初值",
    "US Flash Services PMI": "服务业 PMI 初值", "NAHB Housing Market Index": "住宅建筑商信心指数",
    "Weekly Jobless Claims": "初请失业金人数", "Import Prices": "进口价格",
    "Leading Indicators": "经济领先指标", "Housing Starts": "新屋开工",
    "Philadelphia Fed Business Outlook Survey": "费城联储制造业指数",
    "U. Michigan Final Consumer Survey": "密歇根大学消费者信心终值",
    "Conference Bd - Consumer Confidence": "谘商会消费者信心指数",
    "Pending Home Sales Idx, M/M%": "成屋签约销售环比", "New Home Sales": "新屋销售",
    "Durable Goods": "耐用品订单", "Manufacturing & Trade: Inventories": "工商业库存",
    "PCE Price Idx, M/M%": "PCE 环比", "PCE Price Idx, Y/Y%": "PCE 同比",
    "PCE Core Price Idx, M/M%": "核心 PCE 环比", "PCE Core Price Idx, Y/Y%": "核心 PCE 同比",
    "Consumer Spending, M/M%": "消费支出环比", "Personal Income, M/M%": "个人收入环比",
    "Consumer Price Index": "CPI 发布", "Producer Price Index": "PPI 发布",
    "Employment Situation": "非农就业与失业率", "Job Openings and Labor Turnover Survey": "JOLTS 职位空缺",
    "Nonfarm Payrolls": "新增非农就业", "Unemployment Rate": "失业率",
}


def utc(value):
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def marketwatch(payload):
    embedded = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', payload, re.S)
    if not embedded:
        raise ValueError("missing calendar")
    for group in json.loads(embedded[1])["props"]["pageProps"]["calendarData"]:
        for item in group["events"]:
            name = item["report"].strip()
            if not item.get("dateGMT") or not item.get("time") or item["time"] == "TBA":
                continue
            if "central banks" in item.get("categoryIds", []) and not re.search("FOMC|rate decision", name, re.I):
                continue
            when = datetime.fromisoformat(item["dateGMT"])
            if not when.tzinfo:
                continue
            event = {"id": str(item["id"]), "at": utc(when), "name": REPORTS.get(name, name),
                     "report": name, "period": item.get("period", ""), "source": "MarketWatch", "url": MARKETWATCH}
            for key in ("forecast", "actual", "previous"):
                if item.get(key) not in (None, "", "-", "N/A"):
                    event[key] = str(item[key])
            yield event


def auctions(payload):
    for item in json.loads(payload):
        if not item.get("competitiveAuctionCloseTime") or not item.get("competitiveAuctionCloseDate"):
            continue
        stamp = item["competitiveAuctionCloseDate"][:10] + " " + item["competitiveAuctionCloseTime"]
        when = datetime.strptime(stamp, "%Y-%m-%d %I:%M %p").replace(tzinfo=EASTERN)
        term = item["securityTerm"].replace("-Week", " 周").replace("-Year", " 年").replace("-Month", " 个月")
        kind = "TIPS" if item.get("inflationIndexedSecurity") == "Yes" else "美债"
        yield {"id": item["cusip"] + stamp[:10], "name": f"{term} {kind}拍卖截标", "at": utc(when),
               "source": "TreasuryDirect", "url": "https://www.treasurydirect.gov/auctions/upcoming/"}


def meetings(payload):
    sections = re.split(r"(\d{4}) FOMC Meetings", payload)
    for year, block in zip(sections[1::2], sections[2::2]):
        for month, dates in re.findall(r'fomc-meeting__month[^>]*><strong>([^<]+)</strong>.*?'
                                       r'fomc-meeting__date[^>]*>([\d-]+\*?)</div>', block, re.S):
            # The Fed publishes the meeting dates, not a guaranteed release hour.
            month = month.strip().split("/")[-1][:3]
            day = dates.rstrip("*").split("-")[-1]
            date = datetime.strptime(f"{year}-{month}-{day}", "%Y-%b-%d").date().isoformat()
            yield {"id": date, "date": date, "name": "美联储议息决议" + ("与经济预测" if "*" in dates else ""),
                   "source": "Federal Reserve", "url": FED}


def releases(payload):
    for event in payload.split("BEGIN:VEVENT")[1:]:
        start = re.search(r"DTSTART;TZID=US-Eastern:(\d+T\d+)", event)
        title = re.search(r"SUMMARY:([^\n\r]+)", event)
        if not start or not title or title[1] not in REPORTS:
            continue
        when = datetime.strptime(start[1], "%Y%m%dT%H%M%S").replace(tzinfo=EASTERN)
        yield {"id": start[1] + title[1], "at": utc(when), "name": REPORTS[title[1]],
               "source": "BLS", "url": "https://www.bls.gov/schedule/news_release/"}


SOURCES = {"MarketWatch": (MARKETWATCH, marketwatch), "TreasuryDirect": (TREASURY, auctions),
           "Federal Reserve": (FED, meetings), "BLS": (BLS, releases)}


def refresh_calendar(previous, now, download):
    def collect(url, parse):
        return list(parse(download(url).decode("utf-8-sig")))

    stamp = utc(now)
    times = dict(previous.get("updated", {}))
    retained = set(previous.get("retained", []))
    events = {(event["source"], event["id"]): event for event in previous.get("events", [])}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {}
        for source, (url, parse) in SOURCES.items():
            delay = timedelta(minutes=25) if source == "MarketWatch" else timedelta(hours=6)
            if source not in times or now - datetime.fromisoformat(times[source]) >= delay:
                jobs[source] = pool.submit(collect, url, parse)
        for source, future in jobs.items():
            try:
                incoming = future.result()
                if not incoming:
                    raise ValueError("empty schedule")
            except (ValueError, KeyError, IndexError, OSError, TypeError) as exc:
                print(f"{source} calendar: {exc}", file=sys.stderr)
                retained.add(source)
                continue
            times[source] = stamp
            retained.discard(source)
            # Replace upcoming schedules, including dates withdrawn by the publisher.
            prior = events.copy()
            events = {k: e for k, e in events.items() if k[0] != source or e.get("at", e.get("date")) < stamp}
            for event in incoming:
                key = (source, event["id"])
                old = prior.get(key, {})
                if source == "MarketWatch":
                    if event["at"] > stamp and "actual" not in event and "forecast" in event:
                        event["forecast_at"] = stamp
                    elif (old.get("at") == event["at"] and old.get("forecast_at")
                          and old["forecast_at"] < event["at"] and old.get("forecast")):
                        event.update(forecast=old["forecast"], forecast_at=old["forecast_at"])
                    if old.get("actual") and not event.get("actual") and old["at"] == event["at"]:
                        event = old
                events[key] = event
    first = (now - timedelta(days=45)).date().isoformat()
    last = (now + timedelta(days=120)).date().isoformat()
    selected = [e for e in events.values() if first <= (e.get("at") or e["date"])[:10] <= last]
    return {"updated": times, "retained": sorted(retained),
            "events": sorted(selected, key=lambda e: e.get("at") or e["date"])}
