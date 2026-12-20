# covers: agents/routines/translate.py
from __future__ import annotations

import re
import unittest

from agents.routines import translate

_TARGET = re.compile(r"\bi18n-[a-z]+\b")


def named_targets(labels: list[str]) -> list[str]:
    """Return the ``i18n-*`` make targets the step labels name, in order.

    Args:
        labels: the routine's step labels.
    """
    found: list[str] = []
    for label in labels:
        found.extend(t for t in _TARGET.findall(label) if t not in found)
    return found


class TestTranslateRoutine(unittest.TestCase):
    def test_the_steps_name_the_i18n_targets(self) -> None:
        targets = named_targets([step.label for step in translate.STEPS])
        self.assertEqual(
            targets, ["i18n-extract", "i18n-prune", "i18n-translate", "i18n-retry"]
        )


if __name__ == "__main__":
    unittest.main()
