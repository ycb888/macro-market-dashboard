from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from economic_calendar import refresh_calendar
from fetch_dashboard import due, fetch_fred, read_fred, read_fred_table, record, transform, update_series
from fetch_market_news import build_snapshot, select_items, updated_item
from market_news_rules import classify, reported_move
from news_quality import acceptable_translation


NOW = datetime(2026, 12, 8, 20, tzinfo=UTC)


class MarketDataTests(unittest.TestCase):
    def test_transform_compares_calendar_months_and_scales_payroll(self):
        levels = {"2025-12-01": 100, "2026-09-01": 100, "2026-11-01": 102, "2026-12-01": 103}
        self.assertEqual(transform("cpi", levels), {"2026-12-01": 3.0})
        self.assertEqual(transform("core_cpi_mom", levels), {"2026-12-01": .9804})
        self.assertEqual(transform("payroll", levels), {"2026-12-01": 1000})
        self.assertEqual(transform("payroll", {"2025-12-01": 102, "2026-01-01": 100}), {"2026-01-01": -2000})

    def test_liquidity_inputs_share_units(self):
        day = "2026-11-25"
        for key, amount in [("fed_assets", 1200), ("tga", 1200), ("rrp", 1.2)]:
            self.assertEqual(transform(key, {day: amount}), {day: 12})

    def test_different_cpi_methods_are_not_spliced(self):
        old = record("cpi", "CPI", "growth", "monthly", "FRED", "https://fred.stlouisfed.org/series/CPIAUCSL",
                     {"2026-10-01": 4.1})
        new = {**old, "url": "https://fred.stlouisfed.org/series/CPIAUCNS", "history": [["2026-11-01", 3.7]]}
        updated, _ = update_series({"cpi": old}, ["cpi"], {"cpi": new}, NOW)
        self.assertEqual(updated["cpi"]["history"], [["2026-11-01", 3.7]])

    def test_success_and_retry_clocks_are_independent(self):
        accepted = {"fetch_status": "ok", "last_success_at": (NOW - timedelta(minutes=30)).isoformat()}
        failed = {**accepted, "fetch_status": "retained", "last_attempt_at": accepted["last_success_at"]}
        fallback = {**failed, "fetch_status": "fallback"}
        self.assertFalse(due(accepted, NOW, 12))
        self.assertTrue(due(failed, NOW, 12))
        self.assertTrue(due(fallback, NOW, 12))
        self.assertTrue(due(accepted, NOW, 0))

    @patch("fetch_dashboard.read_fred_table", side_effect=TimeoutError("simulated table timeout"))
    def test_timed_out_batch_is_retried_one_series_at_a_time(self, table):
        def fetch(keys, start, *, attempts=1):
            if len(keys) > 1:
                raise TimeoutError("simulated batch timeout")
            return {keys[0]: {"2026-12-07": 100.0}}

        with patch("fetch_dashboard.read_fred", side_effect=fetch), ThreadPoolExecutor() as pool:
            recovered = fetch_fred(["sp500", "vix"], {}, NOW, pool)
        self.assertEqual(table.call_count, 2)
        self.assertEqual(recovered, {"SP500": {"2026-12-07": 100.0}, "VIXCLS": {"2026-12-07": 100.0}})

    @patch("fetch_dashboard.subprocess.run")
    def test_fred_table_validates_the_series_and_reads_both_row_formats(self, run):
        run.return_value.stdout = b"""
            <th scope="row">Series ID</th><td>T10Y2Y</td>
            <table id="data-table-observations">
              <th>2024-01-02</th><td>9.8</td>
              <th scope="row" class="pe-5">2026-12-03</th><td class="pe-5"> -0.14</td>
              <th>2026-12-04</th><td> . </td>
            </table>
            <div id="extra-rows">
              #2026-12-05| .
              #2026-12-07| 0.18
            </div><div>#2026-12-08| 999</div>"""
        start = NOW.date() - timedelta(days=10)
        self.assertEqual(read_fred_table("T10Y2Y", start), {"2026-12-03": -.14, "2026-12-07": .18})
        with self.assertRaises(ValueError):
            read_fred_table("DGS2", start)

    @patch("fetch_dashboard.read_fred", side_effect=TimeoutError("simulated CSV timeout"))
    @patch("fetch_dashboard.read_fred_table", return_value={"2026-12-07": 3.49})
    def test_current_table_avoids_another_graph_request(self, table, csv):
        with ThreadPoolExecutor() as pool:
            result = fetch_fred(["hy_oas"], {}, NOW, pool)
        self.assertEqual(result, {"BAMLH0A0HYM2": {"2026-12-07": 3.49}})
        self.assertEqual(csv.call_count, 1)
        self.assertEqual(table.call_count, 1)

    def test_older_observation_cannot_replace_last_good_record(self):
        old = record("sp500", "S&P 500", "index", "daily", "FRED", "https://example.org",
                     {"2026-12-07": 7222.54})
        old["last_success_at"] = "2026-12-07T20:00:00Z"
        older = {**old, "history": [["2026-12-06", 7200.00]]}
        snapshots, accepted = update_series({"sp500": old}, ["sp500"], {"sp500": older}, NOW)
        self.assertEqual(accepted, 0)
        self.assertEqual(snapshots["sp500"]["fetch_status"], "retained")
        self.assertEqual(snapshots["sp500"]["last_success_at"], old["last_success_at"])
        self.assertEqual(snapshots["sp500"]["history"], old["history"])

    def test_alfred_uses_the_latest_vintage_column(self):
        csv = b"observation_date,DGS2_20261201,DGS2_20261208\n2026-12-04,4.65,4.79\n"
        with patch("fetch_dashboard.download", return_value=csv) as download:
            result = read_fred(["DGS2"], NOW.date(), archive=True)
        self.assertEqual(result, {"DGS2": {"2026-12-04": 4.79}})
        self.assertIn("https://alfred.stlouisfed.org", download.call_args.args[0])


class CalendarTests(unittest.TestCase):
    def calendar(self, previous, now, **data):
        event = dict(id="1", source="MarketWatch", at="2026-12-08T19:00:00Z", **data)
        with patch("economic_calendar.SOURCES", {"MarketWatch": ("test", lambda _: [event])}):
            return refresh_calendar(previous, now, lambda _: b"payload")

    def test_preserve_forecast_captured_before_release(self):
        first = self.calendar({}, NOW - timedelta(hours=2), forecast="0.4%")
        missing = self.calendar(first, NOW - timedelta(minutes=75))
        final = self.calendar(missing, NOW, forecast="0.2%", actual="0.3%")
        event = final["events"][0]
        self.assertEqual(event["forecast"], "0.4%")
        self.assertEqual(event["forecast_at"], "2026-12-08T18:00:00Z")
        self.assertEqual(event["actual"], "0.3%")

    def test_post_release_forecast_is_not_backdated(self):
        final = self.calendar({}, NOW, forecast="0.2%", actual="0.3%")
        self.assertNotIn("forecast_at", final["events"][0])


class NewsTests(unittest.TestCase):
    def test_official_releases_have_their_own_retention_window(self):
        items = [{"group": "fed", "url": f"https://www.federalreserve.gov/{days}", "title": "Federal Reserve issues FOMC statement",
                  "published_at": (NOW - timedelta(days=days)).isoformat()} for days in (10, 58, 96)]
        with patch("fetch_market_news.fetch", return_value=None):
            result = build_snapshot({"items": items}, NOW)
        self.assertEqual(len(result["items"]), 2)
        self.assertTrue(all(item["priority"] == "high" for item in result["items"]))

    def test_same_headline_links_sources_and_does_not_predict_a_move(self):
        event = {"title": "Gold Falls as Markets Await Fed Decision", "published_at": "2026-12-07T13:00:00Z"}
        merged = select_items([{**event, "url": "https://" + group + ".com", "group": group, "source": group}
                               for group in ("bloomberg", "bbc")])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["related"][0]["source"], "bbc")
        self.assertEqual(merged[0]["reported_move"]["direction"], "down")
        self.assertEqual(classify(event["title"])[1]["direction"], "watch")

    def test_reported_futures_are_not_a_forward_market_signal(self):
        title = "US Stock Futures Rise as Nvidia Gains After Four-Day Rout"
        self.assertEqual(reported_move(title), {"direction": "up", "market": "美股股指期货"})
        self.assertEqual(classify(title)[1]["direction"], "watch")
        self.assertIsNone(reported_move("US Stocks May Rise After Fed Decision"))
        self.assertEqual(reported_move("Nasdaq 100 Futures Slide Amid Rate Uncertainty")["direction"], "down")
        self.assertEqual(reported_move("Nvidia Shares Fall Ahead of Earnings")["market"], "英伟达 (NVDA)股价")
        self.assertEqual(classify("US Imposes New Tariffs on China")[1]["direction"], "bearish")

    def test_translation_rejects_corruption_and_wrong_units(self):
        source = "The Federal Reserve raised rates by 25 basis points to 4.75%."
        self.assertTrue(acceptable_translation(source, "美联储加息25个基点，利率升至4.75%。"))
        self.assertFalse(acceptable_translation(source, "美联储加息25个基点，利率升至4.75%。தமிழ்"))
        self.assertFalse(acceptable_translation(source, "美联储加息25%，利率升至4.75个基点。"))
        self.assertFalse(acceptable_translation(source, "美联储加息25个基点，利率升至4.57%。"))
        self.assertFalse(acceptable_translation("Nvidia stock rose.", "股价上涨，"))
        self.assertFalse(acceptable_translation("US Treasuries rallied.", "美国的国库就像股票滑动一样。"))
        self.assertFalse(acceptable_translation("Gold fell.", "黄金上涨。"))
        self.assertTrue(acceptable_translation("Treasuries rallied.", "美债上涨。"))

    def test_old_corrupt_translation_is_removed_before_publication(self):
        item = {"title": "US Stocks Rise", "facts": "US stocks rose.", "facts_zh": "美股上涨。 தமிழ்",
                "translation_checked": True}
        cleaned = updated_item(item)
        self.assertNotIn("facts_zh", cleaned)
        self.assertNotIn("translation_checked", cleaned)
        self.assertEqual(cleaned["reported_move"]["market"], "美股")

    def test_all_feeds_failing_does_not_fake_a_new_collection_time(self):
        previous = {"collected_at": "2026-12-08T17:00:00Z", "items": [], "feeds": {}}
        with patch("fetch_market_news.fetch", return_value=None):
            result = build_snapshot(previous, NOW)
        self.assertEqual(result["collected_at"], previous["collected_at"])
        self.assertEqual(result["checked_at"], "2026-12-08T20:00:00Z")
        self.assertTrue(all(feed["status"] == "unavailable" for feed in result["feeds"].values()))


if __name__ == "__main__":
    unittest.main()
