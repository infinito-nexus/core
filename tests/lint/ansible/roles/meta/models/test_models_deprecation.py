from __future__ import annotations

import unittest
from datetime import UTC, date, datetime, timedelta

from utils.models.checks import deprecated
from utils.models.schema import model_of, models

REMOTE = {
    "kind": "remote",
    "purpose": "chat",
    "version": "1.0.0",
    "requires": {},
    "rank": {"chat": 1},
    "provider": "openai",
    "family": "fixture",
    "model": "openai/fixture",
}


def _today() -> date:
    return datetime.now(UTC).date()


class TestModelsDeprecation(unittest.TestCase):
    def test_no_shipped_remote_model_is_past_its_retirement(self) -> None:
        retired = deprecated(models(), _today())
        self.assertFalse(
            retired,
            "remote models past their recorded deprecates date; move each to its "
            "family's successor:\n" + "\n".join(f"  - {line}" for line in retired),
        )

    def test_negative_control_a_past_date_fails_and_a_future_one_passes(self) -> None:
        today = _today()
        past = model_of(
            "old", {**REMOTE, "deprecates": today - timedelta(days=1)}, "svc"
        )
        future = model_of(
            "new", {**REMOTE, "deprecates": today + timedelta(days=61)}, "svc"
        )
        local = model_of(
            "file",
            {**REMOTE, "kind": "huggingface", "repo": "o/r", "deprecates": today},
            "svc",
        )
        self.assertEqual(
            deprecated([past, future, local], today),
            [f"svc/old: openai/fixture retired on {today - timedelta(days=1)}"],
        )


if __name__ == "__main__":
    unittest.main()
