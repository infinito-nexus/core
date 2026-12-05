from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .gate import BOT_BRANCH_PREFIXES

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

RULES_VARIABLE = "CI_AUTO_MERGE_RULES"


class RulesError(ValueError):
    pass


_RULE_KEYS = frozenset({"author", "labels"})


@dataclass(frozen=True)
class Rule:
    author: str
    labels: frozenset[str]

    def describe(self) -> str:
        labels = ", ".join(f"`{label}`" for label in sorted(self.labels))
        return f"author `{self.author}` with the labels {labels}"


def parsed(text: str) -> tuple[Rule, ...]:
    """The fast-lane rules *text* declares.

    Args:
        text: the value of ``CI_AUTO_MERGE_RULES``, a JSON array of
            ``{"author": <update bot>, "labels": [<label>, ...]}``; empty or
            blank declares no rule.

    Returns:
        one rule per array entry, in order.

    Raises:
        RulesError: naming the entry and what is wrong with it.
    """
    if not text.strip():
        return ()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise RulesError(f"{RULES_VARIABLE} is no JSON: {error}") from error
    if not isinstance(data, list):
        raise RulesError(f"{RULES_VARIABLE} must be a JSON array of rules")
    return tuple(_rule(index, entry) for index, entry in enumerate(data))


def _rule(index: int, entry: Any) -> Rule:
    where = f"{RULES_VARIABLE}[{index}]"
    if not isinstance(entry, dict) or set(entry) != _RULE_KEYS:
        raise RulesError(f"{where} must be an object with exactly author and labels")
    author, labels = entry["author"], entry["labels"]
    if not isinstance(author, str) or author not in BOT_BRANCH_PREFIXES:
        bots = ", ".join(sorted(BOT_BRANCH_PREFIXES))
        raise RulesError(f"{where}: author {author!r} is no update bot ({bots})")
    if (
        not isinstance(labels, list)
        or not labels
        or not all(isinstance(label, str) and label.strip() for label in labels)
    ):
        raise RulesError(f"{where}: labels must be a non-empty list of label names")
    return Rule(author, frozenset(labels))


def matching(rules: Iterable[Rule], pr: Mapping[str, Any]) -> Rule | None:
    """The first rule *pr* satisfies.

    Args:
        rules: the parsed fast-lane rules.
        pr: the pull request as the REST API returns it.

    Returns:
        the first rule whose author opened *pr* and whose labels *pr* all
        carries, ``None`` when no rule does.
    """
    author = pr["user"]["login"]
    names = {label["name"] for label in pr["labels"]}
    return next(
        (rule for rule in rules if rule.author == author and rule.labels <= names),
        None,
    )
