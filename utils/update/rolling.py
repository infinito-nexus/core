"""Rolling pins: pins whose value names something upstream moves under them.

A branch, ``latest`` or a commit that follows the default branch's tip gets
no release an updater could compare against. Such a pin is declared with
``# nocheck: rolling`` plus a reason, on the pin's line or the line above. The
updaters split their work on that declaration: the ``fixed`` run skips every
declared pin, the ``rolling`` run moves declared pins only, so a pull request
never mixes a release step with a rolling move.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.annotations.suppress import is_suppressed_at, marker_reason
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


def is_declared(lines: Sequence[str], line: int) -> bool:
    """Whether the pin on 1-based *line* is declared rolling.

    Args:
        lines: the file's lines.
        line: 1-based line of the pin.
    """
    return is_suppressed_at(lines, line, RULE)


def declared_at(path: Path, line: int) -> bool:
    """:func:`is_declared` for a pin of the file at *path*.

    Args:
        path: file that carries the pin.
        line: 1-based line of the pin.
    """
    return is_declared(read_text(str(path)).splitlines(), line)


def declared_reason(lines: Sequence[str], line: int) -> str | None:
    """The reason the rolling marker of the pin on 1-based *line* states.

    Args:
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


def require(pins: str) -> str:
    """Return *pins* when it names a mode.

    Args:
        pins: the run's mode.

    Raises:
        ValueError: *pins* is not one of ``MODES``.
    """
    if pins not in MODES:
        raise ValueError(f"{PINS_FLAG} must be one of {', '.join(MODES)}, not {pins!r}")
    return pins


def selected(pins: str, declared: bool) -> bool:
    """Whether an updater run in mode *pins* moves a pin.

    Args:
        pins: the run's mode, one of ``MODES``.
        declared: whether the pin is declared rolling.

    Raises:
        ValueError: *pins* names no mode.
    """
    return declared == (require(pins) == ROLLING)


def release_tags(tags: Iterable[str], pinned: str) -> list[str]:
    """Return the tags that name a release of the pin's own flavor.

    Args:
        tags: every tag the pin's upstream publishes.
        pinned: the pinned value; one that is no version has no flavor, so
            only plain release numbers count for it, never a channel- or
            commit-shaped tag such as ``sha-7883e13`` or ``rust-26.04-dev``.
    """
    flavor = version_flavor(pinned)
    return [tag for tag in tags if is_semver(tag) and version_flavor(tag) == flavor]


def add_pins_argument(parser: argparse.ArgumentParser) -> None:
    """Add the required mode flag every updater CLI takes.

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
