from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

CORE_SLUG = "infinito-nexus/core"
CORE_REPOSITORY = f"https://github.com/{CORE_SLUG}"
CORE_KEY = "core"
CORE_FIELDS = ("repository", "version", "commit")
PIN_FILE = "infinito.yml"

_VERSION = re.compile(r"^v\d+\.\d+\.\d+$", re.ASCII)
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class Core:
    """
    Args:
        repository: the core repository URL.
        version: the release tag ``vX.Y.Z``.
        commit: the 40-hex commit the tag points at.
    """

    repository: str
    version: str
    commit: str


def parse_core(data: dict[str, Any], errors: list[str]) -> Core:
    """
    Args:
        data: a repository manifest or a parsed ``infinito.yml``.
        errors: receives one ``core.<field>: <problem>`` line per error.

    Returns:
        The ``core`` pin as given; check *errors* before trusting it.
    """
    value = data.get(CORE_KEY)
    if not isinstance(value, dict):
        errors.append(f"{CORE_KEY}: required mapping of repository, version and commit")
        return Core("", "", "")
    errors.extend(
        f"{CORE_KEY}.{key}: unknown field" for key in value if key not in CORE_FIELDS
    )
    repository = value.get("repository")
    if repository != CORE_REPOSITORY:
        errors.append(
            f"{CORE_KEY}.repository: must be {CORE_REPOSITORY}, the repository the "
            f"verify caller runs, got {repository!r}"
        )
    version = value.get("version")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        errors.append(
            f"{CORE_KEY}.version: must be a release tag vX.Y.Z, got {version!r}"
        )
    commit = value.get("commit")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        errors.append(
            f"{CORE_KEY}.commit: must be a full 40-hex lower-case commit, got {commit!r}"
        )
    return Core(str(repository), str(version), str(commit))
