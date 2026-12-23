from __future__ import annotations

import re
from typing import TYPE_CHECKING, Protocol, TypeVar

from utils.annotations.suppress import is_suppressed_at, marker_reason, rules_on_line
from utils.cache.files import read_text
from utils.update.base import is_semver, version_flavor

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable, Sequence
    from pathlib import Path

RULE = "rolling"
FIXED = "fixed"
ROLLING = "rolling"
MODES = (FIXED, ROLLING)
PINS_FLAG = "--pins"
MIN_REASON_CHARS = 10
_COMMIT_PART = re.compile(r"(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}")
_SOLE_MARKER = re.compile(
    rf"\s*#\s*nocheck\s*:\s*{RULE}(?![\w-]|\s*,).*$", re.IGNORECASE
)


class LocatedPin(Protocol):
    @property
    def config_path(self) -> Path:
        """
        Returns:
            the file that carries the pin.
        """

    @property
    def line(self) -> int:
        """
        Returns:
            the 1-based line of the pin.
        """


PinT = TypeVar("PinT", bound=LocatedPin)


def is_declared(lines: Sequence[str], line: int) -> bool:
    """
    Args:
        lines: the file's lines.
        line: 1-based line of the pin.
    """
    return is_suppressed_at(lines, line, RULE)


def declared_at(path: Path, line: int) -> bool:
    """
    Args:
        path: file that carries the pin.
        line: 1-based line of the pin.
    """
    return is_declared(read_text(str(path)).splitlines(), line)


def declared_reason(lines: Sequence[str], line: int) -> str | None:
    """Args:
        lines: the file's lines.
        line: 1-based line of the pin.

    Returns:
        The text after the marker, empty when it states none, ``None`` when
        neither the pin's line nor the nearest non-empty line above carries
        the marker.
    """
    if line < 1 or line > len(lines):
        return None
    reason = marker_reason(lines[line - 1], RULE)
    if reason is not None:
        return reason
    above = line - 2
    while above >= 0 and not lines[above].strip():
        above -= 1
    return marker_reason(lines[above], RULE) if above >= 0 else None


def drop_marker(line: str) -> str:
    """Args:
        line: one source line without its line break.

    Returns:
        *line* without a comment whose marker names this rule alone, so a pin
        that reached a release stops being declared rolling; a comment that
        names further rules, in its list or in a later marker, is kept.
    """
    match = _SOLE_MARKER.search(line)
    if match is None or rules_on_line(match.group(0)) != {RULE}:
        return line
    return line[: match.start()]


def require(pins: str) -> str:
    """Args:
        pins: the run's mode.

    Raises:
        ValueError: *pins* is not one of ``MODES``.
    """
    if pins not in MODES:
        raise ValueError(f"{PINS_FLAG} must be one of {', '.join(MODES)}, not {pins!r}")
    return pins


def selected(pins: str, declared: bool) -> bool:
    """Args:
        pins: the run's mode, one of ``MODES``.
        declared: whether the pin is declared rolling.

    Raises:
        ValueError: *pins* names no mode.
    """
    return declared == (require(pins) == ROLLING)


def select(entries: Iterable[PinT], pins: str) -> list[PinT]:
    """Args:
        entries: pins carrying their file as ``config_path`` and their
            1-based ``line``.
        pins: the run's mode, one of ``MODES``.

    Returns:
        The entries a run in mode *pins* moves, in their given order.

    Raises:
        ValueError: *pins* names no mode.
    """
    require(pins)
    return [
        entry
        for entry in entries
        if selected(pins, declared_at(entry.config_path, entry.line))
    ]


def _names_a_commit(tag: str) -> bool:
    return any(_COMMIT_PART.fullmatch(part) for part in tag.split("-"))


def release_tags(tags: Iterable[str], pinned: str) -> list[str]:
    """
    Args:
        tags: every tag the pin's upstream publishes; one naming a commit,
            such as ``sha-7883e13``, is a build and never a release.
        pinned: the pinned value; one that is no version or names a commit
            has no flavor, so only plain release numbers count for it, never
            a channel-shaped tag such as ``rust-26.04-dev``.
    """
    flavor = "" if _names_a_commit(pinned) else version_flavor(pinned)
    return [
        tag
        for tag in tags
        if is_semver(tag) and not _names_a_commit(tag) and version_flavor(tag) == flavor
    ]


def add_pins_argument(parser: argparse.ArgumentParser) -> None:
    """
    Args:
        parser: the CLI's parser.
    """
    parser.add_argument(
        PINS_FLAG,
        required=True,
        choices=MODES,
        help=(
            f"`{FIXED}` skips every pin declared `# nocheck: {RULE}`, "
            f"`{ROLLING}` moves those pins only"
        ),
    )
