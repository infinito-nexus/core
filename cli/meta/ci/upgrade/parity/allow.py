from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from pathlib import Path

KINDS = ("security", "redeploy", "comment")
KEYS = {"kind", "path", "line", "reason"}


@dataclass(frozen=True)
class Allowance:
    kind: str
    path: str
    line: re.Pattern
    reason: str


def read_allowances(source: str | Path) -> list[Allowance]:
    """Args:
        source: YAML list of ``{kind, path, line, reason}``: ``path`` is a glob
            over the rendered file, ``line`` a regex over the changed line with
            its leading ``-`` or ``+``, ``kind`` one of `KINDS`.

    Raises:
        TypeError: the file holds no list.
        ValueError: an entry lacks a key, carries another or names another kind.
    """
    entries = load_yaml_any(str(source))
    if not isinstance(entries, list):
        raise TypeError(f"{source}: expected a list of allowances")
    allowances = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != KEYS:
            raise ValueError(f"{source}[{index}]: expected exactly {sorted(KEYS)}")
        if entry["kind"] not in KINDS:
            raise ValueError(f"{source}[{index}]: kind must be one of {KINDS}")
        allowances.append(
            Allowance(
                kind=entry["kind"],
                path=entry["path"],
                line=re.compile(entry["line"]),
                reason=entry["reason"],
            )
        )
    return allowances


def allowance_for(
    path: str, sign: str, text: str, allowances: list[Allowance]
) -> Allowance | None:
    return next(
        (
            allowance
            for allowance in allowances
            if fnmatchcase(path, allowance.path) and allowance.line.search(sign + text)
        ),
        None,
    )
