"""Unit tests for the host runner result composition (Requirement 20.2)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from loom_runner import KILL_POLL_SECONDS, compose_result, legacy_enabled, result_parts, stop_ids  # noqa: E402


class ResultPartsTests(unittest.TestCase):
    def test_last_text_equal_to_final_appears_once(self) -> None:
        final = "All tasks done."
        result = compose_result(final, ["Working on it", "All tasks done."])
        self.assertEqual(result.count(final), 1)
        self.assertEqual(result_parts(final, ["Working on it", final]), [final, "Working on it"])

    def test_text_contained_in_final_is_dropped(self) -> None:
        final = "Step one complete. Step two complete."
        parts = result_parts(final, ["Step two complete.", "Other note"])
        self.assertEqual(parts, [final, "Other note"])

    def test_empty_final_keeps_last_three_distinct(self) -> None:
        texts = ["a", "b", "c", "b", "d"]
        self.assertEqual(result_parts("", texts), ["c", "b", "d"])
        self.assertEqual(compose_result("  ", texts), "c\n\nb\n\nd")

    def test_more_than_three_extras_keeps_last_three(self) -> None:
        texts = ["one", "two", "three", "four", "five"]
        self.assertEqual(result_parts("final", texts), ["final", "three", "four", "five"])

    def test_whitespace_only_texts_dropped(self) -> None:
        texts = ["  ", "\n\t", "real", "   "]
        self.assertEqual(result_parts("done", texts), ["done", "real"])
        self.assertEqual(result_parts("", ["  ", "\n"]), [])
        self.assertEqual(compose_result("", ["  "]), "")


class LegacyOptInTests(unittest.TestCase):
    def test_runner_is_disabled_unless_explicitly_enabled(self) -> None:
        self.assertFalse(legacy_enabled({}))
        self.assertFalse(legacy_enabled({"LOOM_LEGACY_HOST_RUNNER_ENABLED": "false"}))
        self.assertFalse(legacy_enabled({"LOOM_LEGACY_HOST_RUNNER_ENABLED": ""}))
        self.assertTrue(legacy_enabled({"LOOM_LEGACY_HOST_RUNNER_ENABLED": "True"}))
class StopIdsTests(unittest.TestCase):
    def test_only_runs_this_runner_holds_are_stopped(self) -> None:
        self.assertEqual(stop_ids({"stop": ["r1", "r9"]}, ["r1", "r2"]), ["r1"])

    def test_missing_or_malformed_reply_stops_nothing(self) -> None:
        self.assertEqual(stop_ids({}, ["r1"]), [])
        self.assertEqual(stop_ids(None, ["r1"]), [])

    def test_kill_poll_interval_leaves_room_inside_two_seconds(self) -> None:
        self.assertLessEqual(KILL_POLL_SECONDS, 0.5)


if __name__ == "__main__":
    unittest.main()
