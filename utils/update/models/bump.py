from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

from utils.update.level import LEVELS

if TYPE_CHECKING:
    from collections.abc import Iterable

    from utils.cache.artefacts import Artefact
    from utils.models.schema import Model

PATCH, MINOR, MAJOR = LEVELS
NUMBER = re.compile(r"\d+")
SEMVER_PARTS = 3


@dataclass(frozen=True)
class Bump:
    """
    Args:
        role: the role whose files move.
        key: the model key in the role's ``meta/models.yml``.
        level: ``patch``, ``minor`` or ``major``; a major bump opens its own
            pull request marked breaking.
        manifest: manifest key to its new value; None drops the key.
        files: artefact name to the ``cache.artefacts`` keys it rewrites.
        note: ``<old> -> <new>`` for the log.
    """

    role: str
    key: str
    level: str
    manifest: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    note: str = ""


@dataclass(frozen=True)
class Answer:
    """
    Args:
        pin: what the model pins now, as `pin_of` spells it.
        newer: the newest same-family pin upstream; empty when none.
        since: the earliest day upstream is known to have had a newer pin;
            None when upstream names no date.
        bumps: the bumps that follow upstream.
        reports: what upstream holds back from a bump, one line each.
    """

    pin: str
    newer: str = ""
    since: date | None = None
    bumps: tuple[Bump, ...] = ()
    reports: tuple[str, ...] = ()


def numbers(text: str) -> tuple[int, ...]:
    """
    Args:
        text: a model id, release tag or package revision.

    Returns:
        Every number in it, in order; the version the updater compares.
    """
    return tuple(int(found) for found in NUMBER.findall(text))


def template(text: str) -> str:
    """
    Args:
        text: a model id.

    Returns:
        The id with every number replaced by ``#``: two ids of one family
        share it, a dated snapshot or another family does not.
    """
    return NUMBER.sub("#", text)


def same_major(old: str, new: str) -> bool:
    """
    Args:
        old: the pinned id, tag or revision.
        new: a newer one.

    Returns:
        Whether both carry the same first number, the generation.
    """
    return numbers(old)[:1] == numbers(new)[:1]


def semver_of(text: str) -> str:
    """
    Args:
        text: a model id or release tag.

    Returns:
        Its first three numbers as ``MAJOR.MINOR.PATCH``, zero-padded.
    """
    parts = [*numbers(text), 0, 0, 0][:SEMVER_PARTS]
    return ".".join(str(part) for part in parts)


def bumped(version: str, level: str) -> str:
    """
    Args:
        version: a manifest ``version``.
        level: ``patch``, ``minor`` or ``major``.

    Returns:
        The version one step of *level* higher.
    """
    major, minor, patch = (int(part) for part in version.split("."))
    if level == MAJOR:
        return f"{major + 1}.0.0"
    if level == MINOR:
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def highest(levels: Iterable[str]) -> str:
    """
    Args:
        levels: bump levels.

    Returns:
        The highest of them; ``patch`` for none.
    """
    return max(levels, key=LEVELS.index, default=PATCH)


def pin_of(model: Model, files: Iterable[Artefact]) -> str:
    """
    Args:
        model: a declared model.
        files: the artefacts bound to it.

    Returns:
        What the model pins: every bound file as ``<name>@<revision>``, or the
        Ollama digest, or the remote model id.
    """
    listed = sorted(f"{item.name}@{item.revision}" for item in files)
    return ",".join(listed) or model.digest or model.model


def day(value: object) -> date | None:
    """
    Args:
        value: an ISO 8601 timestamp or date upstream sends.

    Returns:
        Its day, or None when it is none.
    """
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
