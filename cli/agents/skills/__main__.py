"""Print what the skills cost an agent, with four characters as one token."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

if TYPE_CHECKING:
    from pathlib import Path

CHARACTERS_PER_TOKEN = 4


@dataclass(frozen=True)
class SkillCost:
    name: str
    description: int
    text: int


def tokens(text: str) -> int:
    return round(len(text) / CHARACTERS_PER_TOKEN)


def measure(skills_dir: Path) -> list[SkillCost]:
    costs = []
    for path in skills_dir.glob("*/SKILL.md"):
        text = read_text(str(path))
        _, front, _ = text.split("---", 2)
        description = load_yaml_str(front)["description"]
        costs.append(SkillCost(path.parent.name, tokens(description), tokens(text)))
    return sorted(costs, key=lambda cost: (-cost.text, cost.name))


def table(costs: list[SkillCost]) -> str:
    total = SkillCost(
        f"{len(costs)} skills",
        sum(cost.description for cost in costs),
        sum(cost.text for cost in costs),
    )
    lines = [f"{'skill':<32}{'description':>12}{'text':>8}"]
    lines += [
        f"{cost.name:<32}{cost.description:>12}{cost.text:>8}"
        for cost in (*costs, total)
    ]
    return "\n".join(lines)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(table(measure(PROJECT_ROOT / "agents" / "skills")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
