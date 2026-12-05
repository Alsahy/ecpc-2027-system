import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import automation


class StreakCalculationTests(unittest.TestCase):
    def test_today_solved_extends_streak(self):
        dates = {"2026-12-05", "2026-12-04", "2026-12-03"}
        self.assertEqual(automation.calculate_streak(dates, "2026-12-05"), 3)

    def test_yesterday_streak_is_preserved_during_today(self):
        dates = {"2026-12-04", "2026-12-03", "2026-12-02"}
        self.assertEqual(automation.calculate_streak(dates, "2026-12-05"), 3)

    def test_streak_expires_after_a_full_missed_day(self):
        dates = {"2026-12-03", "2026-12-02"}
        self.assertEqual(automation.calculate_streak(dates, "2026-12-05"), 0)

    def test_only_consecutive_distinct_dates_count(self):
        dates = {"2026-12-05", "2026-12-04", "2026-12-02"}
        self.assertEqual(automation.calculate_streak(dates, "2026-12-05"), 2)


class CodeforcesActivityTests(unittest.TestCase):
    @patch("automation.requests.get")
    def test_accepted_today_and_yesterday(self, get):
        today = "2026-12-05"
        cairo = automation.CAIRO_TZ
        submissions = [
            {"creationTimeSeconds": int(datetime(2026, 12, 5, 10, tzinfo=cairo).timestamp()), "verdict": "WRONG_ANSWER"},
            {"creationTimeSeconds": int(datetime(2026, 12, 5, 9, tzinfo=cairo).timestamp()), "verdict": "OK"},
            {"creationTimeSeconds": int(datetime(2026, 12, 4, 9, tzinfo=cairo).timestamp()), "verdict": "OK"},
            {"creationTimeSeconds": int(datetime(2026, 12, 3, 9, tzinfo=cairo).timestamp()), "verdict": "OK"},
            {"creationTimeSeconds": int(datetime(2026, 12, 2, 9, tzinfo=cairo).timestamp()), "verdict": "WRONG_ANSWER"},
        ]
        response = Mock()
        response.json.return_value = {"status": "OK", "result": submissions}
        response.raise_for_status.return_value = None
        get.return_value = response
        self.assertEqual(automation.fetch_codeforces_activity("sample", today), (True, 3))

    @patch("automation.requests.get")
    def test_no_solve_today_keeps_yesterdays_streak(self, get):
        today = "2026-12-05"
        cairo = automation.CAIRO_TZ
        submissions = [
            {"creationTimeSeconds": int(datetime(2026, 12, 5, 10, tzinfo=cairo).timestamp()), "verdict": "WRONG_ANSWER"},
            {"creationTimeSeconds": int(datetime(2026, 12, 4, 9, tzinfo=cairo).timestamp()), "verdict": "OK"},
            {"creationTimeSeconds": int(datetime(2026, 12, 3, 9, tzinfo=cairo).timestamp()), "verdict": "OK"},
            {"creationTimeSeconds": int(datetime(2026, 12, 2, 9, tzinfo=cairo).timestamp()), "verdict": "WRONG_ANSWER"},
        ]
        response = Mock()
        response.json.return_value = {"status": "OK", "result": submissions}
        response.raise_for_status.return_value = None
        get.return_value = response
        self.assertEqual(automation.fetch_codeforces_activity("sample", today), (False, 2))

    @patch("automation.requests.get")
    def test_api_failure_is_unknown(self, get):
        get.side_effect = automation.requests.RequestException("offline")
        self.assertEqual(automation.fetch_codeforces_activity("sample", "2026-12-05"), (None, None))

    def test_missing_handle_is_unknown(self):
        self.assertEqual(automation.fetch_codeforces_activity("", "2026-12-05"), (None, None))


class NotionUpdateTests(unittest.TestCase):
    @patch("automation.requests.patch")
    def test_updates_both_properties(self, patch_request):
        response = Mock()
        response.raise_for_status.return_value = None
        patch_request.return_value = response
        self.assertTrue(automation.update_member_activity("page-id", True, 4, False, 3))
        payload = patch_request.call_args.kwargs["json"]["properties"]
        self.assertEqual(payload["Solved Today?"]["checkbox"], True)
        self.assertEqual(payload["Streak"]["number"], 4)

    @patch("automation.requests.patch")
    def test_skips_unchanged_values(self, patch_request):
        self.assertTrue(automation.update_member_activity("page-id", False, 2, False, 2))
        patch_request.assert_not_called()

    @patch("automation.requests.patch")
    def test_failed_write_is_reported(self, patch_request):
        patch_request.side_effect = automation.requests.RequestException("offline")
        self.assertFalse(automation.update_member_activity("page-id", True, 4, False, 3))


if __name__ == "__main__":
    unittest.main()
