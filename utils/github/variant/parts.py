"""Which swarm rows run as two jobs, and what keeps the two together.

A swarm row deploys the tree under test twice and tests after each deploy; an
upgrade row deploys its baseline before that. A role lists the variants whose
row is too long for one job under ``swarm.two_jobs`` in its ``meta/tests.yml``;
such a row becomes two jobs on the same axes:

* ``first`` runs the first deploy with all its tests, and ends;
* ``second`` leaves those tests to ``first``, then runs the second deploy with
  its tests. A role whose Playwright suite plants something in the first deploy
  that it reads after the second says so with ``swarm.spans_deploys``, and
  its suite runs in both deploys of ``second``.

A split row whose ``second`` is still too long is listed under
``swarm.third_job`` too: ``third`` deploys what ``second`` deploys, and the two
share the tests of the second deploy. ``second`` runs the browser tests,
``third`` the CLI tests and the detached services.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_TESTS
from utils.symbol_glossary import to_emoji

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

FIRST = "first"
SECOND = "second"
THIRD = "third"
PARTS = (FIRST, SECOND)
ALL_PARTS = (*PARTS, THIRD)
WHOLE = ("",)
PART_GLYPH_WORDS = {"first_job": FIRST, "second_job": SECOND, "third_job": THIRD}


def part_glyph(part: str) -> str:
    """Args:
    part: one of :data:`ALL_PARTS`, empty for a whole row.
    """
    return "".join(
        to_emoji(word) for word, name in PART_GLYPH_WORDS.items() if name == part
    )


def _section(app: str, name: str, root: Path) -> Mapping[str, Any]:
    tests = load_yaml_any(
        str(root / "roles" / app / ROLE_FILE_META_TESTS), default_if_missing={}
    )
    return (tests or {}).get(name) or {}


def declared_variants(app: str, root: Path = PROJECT_ROOT) -> list[int]:
    """Args:
        app: the role id.
        root: the checkout whose roles are read.

    Returns:
        the variants whose swarm row *app* runs as two jobs.
    """
    return _section(app, "swarm", root).get("two_jobs") or []


def third_job_variants(app: str, root: Path = PROJECT_ROOT) -> list[int]:
    """Args:
        app: the role id.
        root: the checkout whose roles are read.

    Returns:
        the variants whose split row *app* runs as three jobs.
    """
    return _section(app, "swarm", root).get("third_job") or []


def spanning_roles(apps: Iterable[str], root: Path = PROJECT_ROOT) -> list[str]:
    """Args:
        apps: the roles a round deploys.
        root: the checkout whose roles are read.

    Returns:
        those whose Playwright suite reads after the second deploy what it
        planted after the first.
    """
    return [app for app in apps if _section(app, "swarm", root).get("spans_deploys")]


def parts_of(app: str, variant: str, mode: str) -> tuple[str, ...]:
    """Args:
        app: the role id.
        variant: the row's comma-separated variant indices.
        mode: the deploy mode of the row.

    Returns:
        :data:`PARTS` for a row its role declares, :data:`ALL_PARTS` for one
        with a third job, :data:`WHOLE` for every other.
    """
    if mode != "swarm" or not variant.isdigit():
        return WHOLE
    if int(variant) not in declared_variants(app):
        return WHOLE
    return ALL_PARTS if int(variant) in third_job_variants(app) else PARTS


def without_lone_parts(
    chunks: Sequence[Sequence[Mapping[str, str]]],
) -> list[list[Mapping[str, str]]]:
    """Args:
        chunks: the chunks a budget or an offset cut out of the sweep.

    Returns:
        *chunks* without every part that misses another part of its row, so a
        row runs with all its parts or not at all.
    """
    held: dict[str, set[str]] = {}
    for chunk in chunks:
        for entry in chunk:
            held.setdefault(entry["row"], set()).add(entry["part"])
    return [
        [
            entry
            for entry in chunk
            if not entry["part"]
            or held[entry["row"]]
            == set(parts_of(entry["apps"], entry["variant"], entry["mode"]))
        ]
        for chunk in chunks
    ]
