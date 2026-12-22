from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from utils.models.checks import MAX_AGE_DAYS
from utils.update.models.answers import load_plan, overdue, remember, save_plan
from utils.update.models.bump import Answer, Bump

DAY = date(2026, 1, 1)
PIN = "openai/gpt-5.4-mini"
BEHIND = {"svc-ai-chat/mini": Answer(PIN, newer="gpt-6.0-mini")}


def _later(days: int) -> date:
    return DAY + timedelta(days=days)


class TestAgeGate(unittest.TestCase):
    def test_a_pin_behind_upstream_past_the_window_fails_and_within_it_passes(
        self,
    ) -> None:
        cached = remember({}, BEHIND, DAY)
        pins = {"svc-ai-chat/mini": PIN}
        self.assertEqual(overdue(cached, pins, _later(MAX_AGE_DAYS)), [])
        (line,) = overdue(cached, pins, _later(MAX_AGE_DAYS + 1))
        self.assertIn("svc-ai-chat/mini", line)

    def test_the_first_sighting_carries_over_later_runs(self) -> None:
        cached = remember({}, BEHIND, DAY)
        cached = remember(cached, BEHIND, _later(60))
        self.assertTrue(
            overdue(cached, {"svc-ai-chat/mini": PIN}, _later(MAX_AGE_DAYS + 1))
        )

    def test_an_upstream_date_older_than_the_first_sighting_counts(self) -> None:
        dated = {
            "svc-ai-chat/mini": Answer(PIN, newer="x", since=_later(-MAX_AGE_DAYS - 1))
        }
        self.assertTrue(
            overdue(remember({}, dated, DAY), {"svc-ai-chat/mini": PIN}, DAY)
        )

    def test_negative_control_a_moved_pin_or_nothing_newer_passes(self) -> None:
        cached = remember({}, BEHIND, DAY)
        late = _later(MAX_AGE_DAYS + 1)
        self.assertEqual(
            overdue(cached, {"svc-ai-chat/mini": "openai/gpt-6.0-mini"}, late), []
        )
        current = remember({}, {"svc-ai-chat/mini": Answer(PIN)}, DAY)
        self.assertEqual(overdue(current, {"svc-ai-chat/mini": PIN}, late), [])

    def test_a_new_pin_restarts_the_clock(self) -> None:
        cached = remember({}, BEHIND, DAY)
        moved = {
            "svc-ai-chat/mini": Answer("openai/gpt-5.5-mini", newer="gpt-6.0-mini")
        }
        cached = remember(cached, moved, _later(MAX_AGE_DAYS))
        pins = {"svc-ai-chat/mini": "openai/gpt-5.5-mini"}
        self.assertEqual(overdue(cached, pins, _later(MAX_AGE_DAYS + 1)), [])

    def test_an_unanswered_model_keeps_its_cached_answer(self) -> None:
        cached = remember(remember({}, BEHIND, DAY), {}, _later(30))
        self.assertTrue(
            overdue(cached, {"svc-ai-chat/mini": PIN}, _later(MAX_AGE_DAYS + 1))
        )


class TestPlanFile(unittest.TestCase):
    def test_saved_bumps_load_back_unchanged(self) -> None:
        bumps = [
            Bump(
                "r",
                "k",
                "major",
                {"model": "m", "deprecates": None},
                {"f": {"bytes": "1"}},
                "n",
            )
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache" / "plan.json"
            save_plan(path, bumps)
            self.assertEqual(load_plan(path), bumps)
            self.assertEqual(load_plan(Path(tmp) / "absent.json"), [])


if __name__ == "__main__":
    unittest.main()
