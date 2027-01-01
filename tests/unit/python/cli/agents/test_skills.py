# covers: agents/skills/**
"""Unit tests for the cost of the skills in an agent's context."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.agents.skills.__main__ import SkillCost, measure, table


def _skill(root: Path, name: str, description: str, body: str) -> int:
    path = root / name / "SKILL.md"
    path.parent.mkdir()
    text = f"---\nname: {name}\ndescription: >\n  {description}\n---\n\n{body}\n"
    path.write_text(text, encoding="utf-8")
    return len(text)


class TestSkillCost(unittest.TestCase):
    def test_measures_description_and_text_with_the_longest_text_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            short = _skill(root, "i8-short", "a" * 39, "b" * 10)
            long = _skill(root, "i8-long", "c" * 79, "d --- e " * 100)
            (root / "notes").mkdir()
            costs = measure(root)
        self.assertEqual(
            costs,
            [
                SkillCost("i8-long", 20, round(long / 4)),
                SkillCost("i8-short", 10, round(short / 4)),
            ],
        )

    def test_the_last_line_adds_all_skills_up(self):
        last = table([SkillCost("i8-a", 3, 20), SkillCost("i8-b", 4, 30)])
        self.assertEqual(last.splitlines()[-1].split(), ["2", "skills", "7", "50"])


if __name__ == "__main__":
    unittest.main()
