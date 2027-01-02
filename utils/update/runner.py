"""Bump the pinned GitHub-hosted Ubuntu runner labels.

GitHub lists its hosted images in the runner-images README; per architecture
the newest Ubuntu label whose image carries no preview or beta badge is the
target. The labels stand in the ``runs-on`` of the workflows and in ``RUNNERS``
of ``utils/github/variant/pools.py``, which the matrix hands the deploy jobs.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

IMAGES_README = "https://raw.githubusercontent.com/actions/runner-images/main/README.md"
LABEL_SUFFIXES = {"x64": "", "arm64": "-arm"}
"""What a label of each architecture of the images table ends in."""

_LABEL = re.compile(r"ubuntu-(\d{2})\.(\d{2})(-arm)?(?![\w.-])")
_LABEL_LINE = re.compile(r"^(?:.*\bruns-on:|RUNNERS\b).*$", re.MULTILINE)
_PRERELEASE = re.compile(r"preview|beta", re.IGNORECASE)


def _parts(label: re.Match[str]) -> tuple[tuple[int, int], str]:
    return (int(label[1]), int(label[2])), label[3] or ""


def newest_ubuntu_label(readme: str, architecture: str) -> str | None:
    """Return the newest GA Ubuntu label listed in the images table.

    Args:
        readme: text of the runner-images README.
        architecture: key of :data:`LABEL_SUFFIXES`, as the table names it.
    """
    suffix = LABEL_SUFFIXES[architecture]
    versions: list[tuple[int, int]] = []
    for row in readme.splitlines():
        cells = [cell.strip() for cell in row.split("|")]
        if len(cells) < 5 or not cells[1].startswith("Ubuntu"):
            continue
        if _PRERELEASE.search(cells[1]) or cells[2] != architecture:
            continue
        found = map(_parts, _LABEL.finditer(cells[3]))
        versions += [version for version, ending in found if ending == suffix]
    if not versions:
        return None
    major, minor = max(versions)
    return f"ubuntu-{major:02d}.{minor:02d}{suffix}"


def bump_text(text: str, label: str) -> str:
    """Raise every older Ubuntu label of the architecture of *label* that a
    ``runs-on`` or the ``RUNNERS`` table of *text* names.

    Args:
        text: workflow or module source.
        label: target label, ``ubuntu-NN.NN`` or ``ubuntu-NN.NN-arm``.
    """
    target, suffix = _parts(_LABEL.fullmatch(label))

    def _raise(match: re.Match[str]) -> str:
        version, ending = _parts(match)
        return label if ending == suffix and version < target else match[0]

    return _LABEL_LINE.sub(lambda line: _LABEL.sub(_raise, line[0]), text)


def bump_file(path: Path, label: str) -> bool:
    """Rewrite the labels in *path* to *label*; return whether it changed.

    Args:
        path: file that names runner labels.
        label: target label, see :func:`bump_text`.
    """
    text = path.read_text(  # nocheck: cache-read — read-then-write of the same file; cached read would go stale
        encoding="utf-8"
    )
    bumped = bump_text(text, label)
    if bumped == text:
        return False
    path.write_text(bumped, encoding="utf-8")
    return True


def bump_workflows(workflows_dir: Path, label: str) -> list[Path]:
    """Rewrite the workflows under *workflows_dir* to *label*; return the changed files.

    Args:
        workflows_dir: directory holding the workflow YAML files.
        label: target label, see :func:`bump_text`.
    """
    return [
        path for path in sorted(workflows_dir.glob("*.y*ml")) if bump_file(path, label)
    ]
