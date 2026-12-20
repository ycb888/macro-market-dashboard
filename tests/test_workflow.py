from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fetch_dashboard
from refresh_workflow import new_incident, news_state, plan, refresh


NOW = datetime(2026, 12, 20, 21, tzinfo=UTC)


def minutes_ago(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat()


def indicator(age, status="retained", source="FRED"):
    return {"last_success_at": minutes_ago(age), "last_attempt_at": minutes_ago(1),
            "source": source, "fetch_status": status, "history": [["2026-11-01", 10]]}


class ScheduleTests(unittest.TestCase):
    def test_overdue_is_strict_and_not_based_on_the_last_attempt(self):
        series = {
            "wti": indicator(60),
            "brent": indicator(61, source="ALFRED · St. Louis Fed"),
            "core_cpi": indicator(780, "ok"),
            "ppi": indicator(781, "ok"),
            "hy_oas": indicator(781, "fallback", "ALFRED · St. Louis Fed"),
            "ust2y": indicator(900, source="U.S. Treasury"),
        }
        self.assertEqual(fetch_dashboard.overdue_fred(series, NOW), ["brent", "ppi", "hy_oas"])

    def test_news_thresholds_and_manual_modes(self):
        fresh = {"collected_at": minutes_ago(5)}
        self.assertEqual(plan("scheduled", fresh, NOW), (False, False))
        self.assertEqual(plan("scheduled", {"collected_at": minutes_ago(30)}, NOW), (True, True))
        self.assertEqual(plan("watch", {"collected_at": minutes_ago(35)}, NOW), (False, False))
        self.assertEqual(plan("watch", {"collected_at": minutes_ago(36)}, NOW), (True, True))
        self.assertEqual(plan("auto", fresh, NOW), (True, True))
        self.assertEqual(plan("news", fresh, NOW), (True, False))
        self.assertEqual(plan("metrics", {}, NOW), (False, True))
        self.assertEqual(news_state({"collected_at": minutes_ago(90)}, NOW), "due")

    def test_alerts_only_for_a_new_failure_or_escalation(self):
        before = {"collected_at": minutes_ago(40), "checked_at": minutes_ago(40)}
        failed = {**before, "checked_at": minutes_ago(0)}
        self.assertTrue(new_incident(before, failed, NOW))
        self.assertFalse(new_incident(failed, failed, NOW + timedelta(minutes=50)))
        late = NOW + timedelta(minutes=51)
        again = {**failed, "checked_at": late.isoformat()}
        self.assertTrue(new_incident(failed, again, late))
        self.assertFalse(new_incident(again, again, late + timedelta(hours=1)))
        self.assertFalse(new_incident(again, {"collected_at": late.isoformat()}, late))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        data = self.root / "data"
        data.mkdir()
        self.news = data / "market_news.json"
        self.board = data / "market_dashboard.json"
        self.snapshot = {"collected_at": minutes_ago(10), "items": []}
        self.news.write_text(json.dumps(self.snapshot))
        self.dashboard = {"series": {"brent": indicator(61), "wti": indicator(20), "cpi": indicator(70, "ok")},
                          "calendar": {"events": [{"id": "unchanged"}]}, "collected_at": minutes_ago(10)}
        self.board.write_text(json.dumps(self.dashboard))
        for module in ("refresh_workflow", "fetch_dashboard"):
            clock = patch(module + ".datetime", wraps=datetime)
            clock.start().now.return_value = NOW
            self.addCleanup(clock.stop)
        summary = patch("refresh_workflow.report")
        summary.start()
        self.addCleanup(summary.stop)

    @patch("refresh_workflow.publish")
    @patch("refresh_workflow.collect")
    def test_watch_can_recover_indicators_without_rewriting_fresh_news(self, collect, publish):
        self.assertEqual(refresh(self.root, "watch"), {"alert": False, "translate": False, "recover": True})
        collect.assert_not_called()
        publish.assert_not_called()

    @patch("refresh_workflow.publish")
    @patch("refresh_workflow.collect")
    def test_watch_catches_up_only_once_and_forwards_translation(self, collect, publish):
        self.news.write_text(json.dumps({"collected_at": minutes_ago(55)}))

        def update(script, output, *args):
            if output == self.news:
                output.write_text(json.dumps({"collected_at": minutes_ago(0), "items": [{"facts": "New"}]}))
            return True

        collect.side_effect = update
        flags = refresh(self.root, "watch")
        self.assertFalse(flags["alert"])
        self.assertTrue(flags["translate"])
        self.assertEqual(collect.call_args_list, [call("fetch_market_news.py", self.news),
                                                call("fetch_dashboard.py", self.board, "--min-hours", "12")])
        self.assertEqual(publish.call_args_list, [call(self.root, self.news.name), call(self.root, self.board.name)])

    @patch("refresh_workflow.publish")
    @patch("refresh_workflow.collect", side_effect=[False, False, True])
    def test_failed_news_does_not_block_indicator_recovery(self, collect, publish):
        self.news.write_text(json.dumps({"collected_at": minutes_ago(95), "items": []}))
        # Test the annotation without reporting a simulated incident to Actions.
        with patch("refresh_workflow.print") as log:
            flags = refresh(self.root, "scheduled")
        self.assertIn("::error", log.call_args.args[0])
        self.assertTrue(flags["alert"])
        self.assertTrue(flags["recover"])
        self.assertEqual(collect.call_count, 3)
        self.assertEqual(publish.call_count, 2)

    @patch("fetch_dashboard.refresh_calendar")
    @patch("fetch_dashboard.collect_series")
    def test_backup_rechecks_and_does_not_touch_other_data(self, collect, calendar):
        collect.return_value = {"brent": {"source": "FRED", "url": "https://fred.stlouisfed.org/series/DCOILBRENTEU",
                                          "history": [["2026-12-18", 80]]}}
        with patch.object(sys, "argv", ["fetch_dashboard.py", "--output", str(self.board), "--overdue-only"]):
            self.assertEqual(fetch_dashboard.main(), 0)
            saved = self.board.read_bytes()
            self.assertEqual(fetch_dashboard.main(), 0)
            self.assertEqual(self.board.read_bytes(), saved)
        collect.assert_called_once_with(["brent"], self.dashboard["series"], NOW)
        calendar.assert_not_called()
        result = json.loads(saved)
        self.assertEqual(result["calendar"], self.dashboard["calendar"])
        for key in ("wti", "cpi"):
            self.assertEqual(result["series"][key], self.dashboard["series"][key])
        self.assertEqual(result["series"]["brent"]["fetch_status"], "ok")
