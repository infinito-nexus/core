from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.annotations.suppress import marker_reason
from utils.cache.artefacts import artefacts
from utils.cache.files import read_text
from utils.cache.hosts import role_dirs
from utils.models.schema import REMOTE, binding_problems, load
from utils.roles.mapping import ROLE_FILE_META_MODELS, ROLE_FILE_META_NETWORKS

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import date
    from pathlib import Path

    from utils.models.schema import Model

MAX_AGE_DAYS = 90
ID_RULE = "model-id"
SCANNED_DIRS = ("roles", "group_vars", "plugins", "library", "utils", "cli")
SCANNED_SUFFIXES = (".yml", ".yaml", ".j2", ".py", ".sh", ".js")
ID_CHARS = "A-Za-z0-9._/:-"
MODEL_PINS = re.compile(r"^\s*(model|digest):\s*\S")
FILE_PINS = re.compile(r"^\s*(revision|sha256):\s*\S")
SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class PinAge:
    """
    Args:
        path: the file, relative to the repository.
        line: the 1-based line of the pin.
        key: the pin key on that line.
        days: whole days since the line's ``git blame`` author date.
    """

    path: str
    line: int
    key: str
    days: int


def binding_breaches() -> list[str]:
    """
    Returns:
        Every role's artefact that binds to no model or to several, and every
        file model no artefact binds to, one line each.

    Raises:
        ValueError: a manifest breaks the schema.
    """
    urls: dict[str, dict[str, str]] = {}
    for artefact in artefacts():
        urls.setdefault(artefact.role, {})[artefact.name] = artefact.url
    return [
        line
        for role_dir in role_dirs()
        for line in binding_problems(
            role_dir.name, load(role_dir), urls.get(role_dir.name, {})
        )
    ]


def identifiers(declared: Iterable[Model]) -> set[str]:
    """
    Args:
        declared: the models, as `utils.models.schema.models` returns them.

    Returns:
        Every alias, provider model id, repository and registry tag they name.
    """
    return {
        value
        for model in declared
        for value in (model.alias, model.model, model.repo, model.tag)
        if value
    }


def _pattern(names: Iterable[str]) -> re.Pattern[str] | None:
    ordered = sorted(set(names), key=len, reverse=True)
    if not ordered:
        return None
    alternatives = "|".join(re.escape(name) for name in ordered)
    return re.compile(f"(?<![{ID_CHARS}])(?:{alternatives})(?![{ID_CHARS}])")


def _exempt(lines: list[str], number: int) -> bool:
    above = lines[number - 2] if number > 1 else ""
    candidates = [lines[number - 1], above if above.lstrip().startswith("#") else ""]
    return any(marker_reason(line, ID_RULE) for line in candidates)


def id_offenders(files: Iterable[Path], names: Iterable[str], root: Path) -> list[str]:
    """
    Args:
        files: the files to scan; a role's ``meta/models.yml`` is skipped.
        names: the declared model identifiers.
        root: the repository root the reported paths are relative to.

    Returns:
        One ``<path>:<line>: <identifier>`` per identifier written outside a
        manifest on a line that carries no ``# nocheck: model-id <reason>``
        itself or in a comment line right above it.
    """
    pattern = _pattern(names)
    if pattern is None:
        return []
    found: list[str] = []
    for path in sorted(files):
        if path.as_posix().endswith(ROLE_FILE_META_MODELS):
            continue
        lines = read_text(str(path)).splitlines()
        for number, line in enumerate(lines, 1):
            match = pattern.search(line)
            if match and not _exempt(lines, number):
                found.append(
                    f"{path.relative_to(root).as_posix()}:{number}: {match[0]}"
                )
    return found


def deprecated(declared: Iterable[Model], today: date) -> list[str]:
    """
    Args:
        declared: the models to check.
        today: the date the check runs on.

    Returns:
        One line per remote model whose recorded ``deprecates`` date is today
        or earlier.
    """
    return [
        f"{model.role}/{model.key}: {model.model} retired on {model.deprecates}"
        for model in declared
        if model.kind == REMOTE and model.deprecates and model.deprecates <= today
    ]


def pin_files(roots: Iterable[Path]) -> list[Path]:
    """
    Args:
        roots: role directories.

    Returns:
        Every manifest and networks file among them that exists.
    """
    return [
        path
        for role in roots
        for path in (role / ROLE_FILE_META_MODELS, role / ROLE_FILE_META_NETWORKS)
        if path.is_file()
    ]


def _blame(repo: Path, path: Path) -> dict[int, int]:
    relative = str(path.relative_to(repo))
    tracked = subprocess.run(
        ["git", "ls-files", "--", relative],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    if not tracked.stdout.strip():
        return {}
    result = subprocess.run(
        ["git", "blame", "--line-porcelain", "--", relative],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    times: dict[int, int] = {}
    line, header = 0, re.compile(r"^[0-9a-f]{40} \d+ (\d+)")
    for row in result.stdout.splitlines():
        started = header.match(row)
        if started:
            line = int(started[1])
        elif row.startswith("author-time "):
            times[line] = int(row.split()[1])
    return times


def pin_ages(repo: Path, files: Iterable[Path], now: int) -> list[PinAge]:
    """
    Args:
        repo: the git work tree.
        files: manifest and networks files inside it.
        now: the epoch second the ages count to.

    Returns:
        The age of every pin line: ``model`` and ``digest`` in a manifest,
        ``revision`` and ``sha256`` in a networks file. A file git does not
        track yet has no aged line.
    """
    found: list[PinAge] = []
    for path in files:
        keys = (
            MODEL_PINS if path.as_posix().endswith(ROLE_FILE_META_MODELS) else FILE_PINS
        )
        times = _blame(repo, path)
        for number, text in enumerate(read_text(str(path)).splitlines(), 1):
            match = keys.match(text)
            if match and number in times:
                days = max(now - times[number], 0) // SECONDS_PER_DAY
                found.append(
                    PinAge(path.relative_to(repo).as_posix(), number, match[1], days)
                )
    return found


def stale(ages: Iterable[PinAge], max_age_days: int) -> list[PinAge]:
    """
    Args:
        ages: pin ages, as `pin_ages` returns them.
        max_age_days: the age a pin may reach.

    Returns:
        The pins older than *max_age_days*.
    """
    return [age for age in ages if age.days > max_age_days]
