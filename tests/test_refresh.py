from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetch_dashboard import due, fetch_fred, read_fred, record, update_series
from fetch_market_news import build_snapshot, updated_item
from market_news_rules import classify, reported_move
from news_quality import acceptable_translation


NOW = datetime(2026, 12, 8, 20, tzinfo=UTC)


class MarketDataTests(unittest.TestCase):
    def test_success_and_retry_clocks_are_independent(self):
        accepted = {"fetch_status": "ok", "last_success_at": (NOW - timedelta(minutes=30)).isoformat()}
        failed = {**accepted, "fetch_status": "retained", "last_attempt_at": accepted["last_success_at"]}
        fallback = {**failed, "fetch_status": "fallback"}
        self.assertFalse(due(accepted, NOW, 12))
        self.assertTrue(due(failed, NOW, 12))
        self.assertTrue(due(fallback, NOW, 12))
        self.assertTrue(due(accepted, NOW, 0))

    def test_timed_out_batch_is_retried_one_series_at_a_time(self):
        def fetch(keys, start, *, attempts=1):
            if len(keys) > 1:
                raise TimeoutError("simulated batch timeout")
            self.assertEqual(attempts, 2)
            return {keys[0]: {"2026-12-07": 100.0}}

        with patch("fetch_dashboard.read_fred", side_effect=fetch), ThreadPoolExecutor() as pool:
            recovered = fetch_fred(["sp500", "vix"], {}, NOW, pool)
        self.assertEqual(recovered, {"SP500": {"2026-12-07": 100.0}, "VIXCLS": {"2026-12-07": 100.0}})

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


class NewsTests(unittest.TestCase):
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
