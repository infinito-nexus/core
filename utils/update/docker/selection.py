from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.docker.image.discovery import RUNNER_ROLE
from utils.update import rolling
from utils.update.docker.compose import _compose_image_lines

if TYPE_CHECKING:
    from collections.abc import Sequence

    from utils.update.docker import DockerImageVersionEntry

KEY_RE = re.compile(r"^(?P<indent>\s*)(?P<key>[A-Za-z0-9_-]+):(?P<rest>.*)$")


def version_lines(lines: Sequence[str]) -> dict[str, int]:
    """Args:
        lines: the lines of a role's ``meta/services.yml``.

    Returns:
        Each top-level service mapped to the 1-indexed line of its own
        ``version:`` key, at whatever indent the service's first key sets.
    """
    found: dict[str, int] = {}
    service: str | None = None
    field_indent: int | None = None
    for number, line in enumerate(lines, start=1):
        match = KEY_RE.match(line)
        if match is None:
            continue
        indent = len(match.group("indent"))
        if indent == 0:
            service, field_indent = match.group("key"), None
            continue
        if service is None:
            continue
        if field_indent is None:
            field_indent = indent
        if indent == field_indent and match.group("key") == "version":
            found.setdefault(service, number)
    return found


def pin_line(entry: DockerImageVersionEntry) -> int | None:
    """Args:
        entry: a role pin, or a compose pin of the pseudo role ``RUNNER_ROLE``.

    Returns:
        The 1-indexed line of its ``version:`` or compose ``image:`` key,
        ``None`` when none is found.
    """
    raw = read_text(str(entry.config_path))
    if entry.role == RUNNER_ROLE:
        line = _compose_image_lines(raw).get(entry.service)
        return None if line is None else line + 1
    return version_lines(raw.splitlines()).get(entry.service)


def selected_entries(
    entries: list[DockerImageVersionEntry], pins: str
) -> list[DockerImageVersionEntry]:
    """Args:
        entries: collected role or compose pins.
        pins: the run's mode from :data:`utils.update.rolling.MODES`.

    Returns:
        The entries :func:`utils.update.rolling.selected` keeps for *pins*.
    """
    rolling.require(pins)
    kept: list[DockerImageVersionEntry] = []
    for entry in entries:
        line = pin_line(entry)
        declared = line is not None and rolling.declared_at(entry.config_path, line)
        if rolling.selected(pins, declared):
            kept.append(entry)
    return kept
