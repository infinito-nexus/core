"""Classify the version step an update commit makes as major, minor or patch.

Standard library only: the runner-label update job installs no dependencies.

Usage: ``python3 -m utils.update.level <base> <head>`` prints the highest
level of every version changed between the two revisions.
"""

from __future__ import annotations

import re
import subprocess
import sys

LEVELS = ("patch", "minor", "major")
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_VERSION_TOKEN_RE = re.compile(r"[0-9a-f]{40}|\d+(?:\.\d+)*")
_DIGEST_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")


def bump_level(old: str, new: str) -> str:
    """Return the level of the step between two versions.

    Args:
        old: version before the update.
        new: version after it.

    Returns:
        ``major`` when the first number changes or either side is a commit
        SHA or carries no number, ``minor`` when the second changes, else
        ``patch``.
    """
    if _SHA_RE.fullmatch(old) or _SHA_RE.fullmatch(new):
        return "major"
    old_parts = re.findall(r"\d+", old)
    new_parts = re.findall(r"\d+", new)
    if not old_parts or not new_parts:
        return "major"
    for index, (before, after) in enumerate(zip(old_parts, new_parts, strict=False)):
        if int(before) != int(after):
            return LEVELS[max(0, 2 - index)]
    return "patch"


def line_level(old: str, new: str) -> str:
    """Return the level of one rewritten line.

    Args:
        old: the line before the update.
        new: the line after it.

    Returns:
        The level of the first version token that differs; ``major`` when
        the lines carry a different number of version tokens or none differs.
    """
    old_tokens = _VERSION_TOKEN_RE.findall(old)
    new_tokens = _VERSION_TOKEN_RE.findall(new)
    if len(old_tokens) != len(new_tokens):
        return "major"
    for before, after in zip(old_tokens, new_tokens, strict=True):
        if before != after:
            return bump_level(before, after)
    return "major"


def _strip_digests(line: str) -> str:
    return _DIGEST_RE.sub("", line)


def _digest_swap(old: str, new: str) -> bool:
    return bool(
        _DIGEST_RE.search(old)
        and _DIGEST_RE.search(new)
        and _strip_digests(old) == _strip_digests(new)
    )


def hunk_levels(removed: list[str], added: list[str]) -> list[str]:
    """Return the level of every line pair one ``-U0`` hunk rewrites.

    Args:
        removed: the hunk's removed lines, without the ``-`` prefix.
        added: the hunk's added lines, without the ``+`` prefix.

    Returns:
        One level per pair, compared with sha256 digests stripped; a pair
        that only swaps a digest takes no level when another pair of the hunk
        changes; ``major`` alone when the sides differ in length.
    """
    if len(removed) != len(added):
        return ["major"]
    pairs = list(zip(removed, added, strict=True))
    bumps = [pair for pair in pairs if not _digest_swap(*pair)] or pairs
    return [line_level(_strip_digests(o), _strip_digests(n)) for o, n in bumps]


def diff_level(diff: str) -> str:
    """Return the highest level of every line pair a ``-U0`` diff rewrites.

    Args:
        diff: output of ``git diff -U0``.

    Returns:
        The highest level of every hunk's pairs (see ``hunk_levels``);
        ``major`` when the diff rewrites nothing.
    """
    levels: list[str] = []
    removed: list[str] = []
    added: list[str] = []

    def flush() -> None:
        if removed or added:
            levels.extend(hunk_levels(removed, added))
        removed.clear()
        added.clear()

    for line in diff.splitlines():
        if line.startswith(("--- ", "+++ ")):
            continue
        if line.startswith("@@"):
            flush()
        elif line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
    flush()
    return max(levels, key=LEVELS.index, default="major")


def main(argv: list[str]) -> int:
    """Print the level of the update between two revisions.

    Args:
        argv: ``[base, head]`` revisions passed to ``git diff``.

    Returns:
        Exit status 0, or 2 on a usage error.
    """
    if len(argv) != 2:
        print("usage: python3 -m utils.update.level <base> <head>", file=sys.stderr)
        return 2
    diff = subprocess.run(
        ["git", "diff", "-U0", argv[0], argv[1]],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    print(diff_level(diff))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
