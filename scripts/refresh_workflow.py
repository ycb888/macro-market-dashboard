#!/usr/bin/env python3
"""Run one serialized GitHub Actions refresh against the live data worktree."""

import argparse
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

from fetch_dashboard import overdue_fred
from news_quality import TRANSLATION_VERSION


NEWS_PAGE = "https://ycb888.github.io/macro-market-dashboard/market-news.html"
SCRIPTS = Path(__file__).resolve().parent
CHICAGO = ZoneInfo("America/Chicago")


def news_state(snapshot, now):
    age = now - datetime.fromisoformat(snapshot["collected_at"])
    if age > timedelta(minutes=90):
        return "late"
    if age > timedelta(minutes=35):
        return "due"
    return "current"


def plan(mode, snapshot, now):
    """Return (collect news, collect regular indicators). Recovery is checked separately."""
    if mode == "watch":
        due = news_state(snapshot, now) != "current"
        return due, due
    if mode == "scheduled" and now - datetime.fromisoformat(snapshot["collected_at"]) < timedelta(minutes=15):
        # Delayed schedules sometimes arrive together. Avoid collecting the same feeds twice.
        return False, False
    return mode != "metrics", mode != "news"


def new_incident(before, after, now):
    state = news_state(after, now)
    if state == "current":
        return False
    # checked_at advances even on total feed failure, collected_at only on success.
    previous_check = datetime.fromisoformat(before.get("checked_at") or before["collected_at"])
    return before["collected_at"] != after["collected_at"] or news_state(before, previous_check) != state


def collect(script, path, *args):
    return subprocess.run([sys.executable, SCRIPTS / script, "--output", path, *args]).returncode == 0


def publish(directory, file):
    subprocess.run(["bash", SCRIPTS / "publish_snapshot.sh", directory, file], check=True)


def report(message):
    print(message, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(message, end="\n\n", file=summary)


def refresh(directory, mode):
    news = directory / "data" / "market_news.json"
    dashboard = directory / "data" / "market_dashboard.json"
    before = json.loads(news.read_text(encoding="utf-8")) if mode != "metrics" else {}
    now = datetime.now(UTC)
    run_news, run_metrics = plan(mode, before, now)
    flags = {"translate": False, "recover": False, "alert": False}
    if run_news:
        ok = collect("fetch_market_news.py", news)
        retried = mode == "watch"
        if not ok and mode in ("auto", "scheduled") and news_state(before, datetime.now(UTC)) != "current":
            retried = True
            ok = collect("fetch_market_news.py", news)
        publish(directory, news.name)
        after = json.loads(news.read_text(encoding="utf-8"))
        checked = datetime.now(UTC)
        stamp = datetime.fromisoformat(after["collected_at"]).astimezone(CHICAGO)
        action = "补跑" if retried or mode == "news" else "采集"
        result = "成功" if ok else "失败，保留上次快照"
        status = f"新闻{action}{result}。最近成功采集 {stamp:%Y-%m-%d %H:%M:%S %Z}（芝加哥时间）。"
        if news_state(after, checked) == "late":
            status += "已超过 90 分钟未更新。"
        report(f"{status} [查看看板]({NEWS_PAGE})")
        flags["alert"] = new_incident(before, after, checked)
        if flags["alert"]:
            print(f"::error title=新闻采集延迟::{status} {NEWS_PAGE}")
        flags["translate"] = any(
            item.get("facts") and not item.get("facts_zh") and item.get("translation_version") != TRANSLATION_VERSION
            for item in after["items"]
        )

    if run_metrics:
        hours = "0" if mode == "metrics" else "12"
        if not collect("fetch_dashboard.py", dashboard, "--min-hours", hours):
            print("::warning::Market indicator sources failed; previous observations are retained.")
        publish(directory, dashboard.name)

    if mode != "news":
        series = json.loads(dashboard.read_text(encoding="utf-8"))["series"]
        overdue = overdue_fred(series, datetime.now(UTC))
        flags["recover"] = bool(overdue)
        if overdue:
            report("备用任务将重新检查以下 FRED / ALFRED 指标。\n\n" + ", ".join(overdue))
    if not (run_news or run_metrics or flags["recover"]):
        report("快照未达到补跑条件，跳过本次采集。")
    return flags


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("mode", choices=("auto", "news", "metrics", "scheduled", "watch"))
    options = parser.parse_args()
    outputs = refresh(options.directory, options.mode)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for name, value in outputs.items():
            print(f"{name}={str(value).lower()}", file=output)
