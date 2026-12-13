from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_NETWORKS, ROLE_FILE_TEMPL_COMPOSE

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

SCOPE_FLAG = "provider_scope"
SHARED_NET = "shared_net"
COMPOSE_BASE = "roles/sys-svc-compose/templates/base.yml.j2"
READ_DIRS: tuple[str, ...] = (
    "templates/",
    "tasks/",
    "handlers/",
    "files/",
    "vars/",
    "defaults/",
    "library/",
)
PROJECT_DIRS: tuple[str, ...] = ("templates/", "files/")
TEXT_SUFFIXES: tuple[str, ...] = (".j2", ".yml", ".yaml", ".sh", ".py", ".service")

UNKNOWN = "unknown"
UNDECLARED = "undeclared"
NO_COMPOSE = "no_compose"
SECOND_COMPOSE = "second_compose"
FOREIGN_CONTAINER = "foreign_container"

_REASONS = {
    UNKNOWN: "is not a role of this repository",
    UNDECLARED: f"does not declare networks.local.{SCOPE_FLAG}: true",
    SHARED_NET: "provides a shared_net overlay, whose subnet lives on the shared "
    "network while its services route out beside the scope",
    NO_COMPOSE: f"has no {ROLE_FILE_TEMPL_COMPOSE}, so its containers come from "
    "elsewhere",
    SECOND_COMPOSE: f"carries a compose project beside {ROLE_FILE_TEMPL_COMPOSE}, "
    "which the scope gate never sees",
    FOREIGN_CONTAINER: "starts a container or compose project outside its own "
    "compose project",
}

_JINJA_COMMENTS = re.compile(r"\{#.*?#\}", re.DOTALL)
_JINJA_EXPRESSIONS = re.compile(r"\{\{.*?\}\}", re.DOTALL)
_NAME_LINES = re.compile(r"(?m)^\s*-?\s*(name|msg|fail_msg|success_msg):.*$")
_TOKEN = re.compile(r"[A-Za-z0-9_.:/=-]+")
_TOP_SERVICES = re.compile(r"(?m)^services:\s*$")
_MODULES = re.compile(
    r"(?:^|\.)(?:docker_(?:container|compose|compose_v2|run|stack)"
    r"|podman_(?:container|pod|play))$"
)
_SDK_STARTS = re.compile(r"(?:^|\.)containers\.(?:run|create)$")
_UNREADABLE = "__jinja__"
_RUNNERS = {"docker", "podman", "container", "nerdctl", _UNREADABLE}
_MANAGEMENT = {"container"}
_STARTS = {"run", "create", "start", "up"}
_COMPOSE_WORDS = {"compose", "docker-compose"}
_REACH = 8


@dataclass(frozen=True)
class Finding:
    """Args:
    kind: one of the module's finding kinds, ``UNDECLARED`` and the rest.
    path: the role-relative file it concerns, ``""`` for the role itself.
    """

    kind: str
    path: str = ""

    def __str__(self) -> str:
        where = f" ({self.path})" if self.path else ""
        return f"{_REASONS[self.kind]}{where}"


def _without_line_comment(line: str) -> str:
    quote = ""
    for index, char in enumerate(line):
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def stripped(text: str) -> str:
    """Args:
        text: a role file's text.

    Returns:
        The text without comments and without task names and messages.
    """
    lines = _JINJA_COMMENTS.sub("", text).splitlines()
    return _NAME_LINES.sub("", "\n".join(map(_without_line_comment, lines)))


def _command(token: str) -> str:
    return token.lower().strip(":").rsplit("/", 1)[-1].rsplit("=", 1)[-1]


def _runs(window: list[str]) -> bool:
    value_due = False
    for word in window:
        if word in _STARTS:
            return True
        if word.startswith("-"):
            value_due = "=" not in word
        elif value_due or word in _MANAGEMENT:
            value_due = False
        else:
            return False
    return False


def starts_containers(text: str) -> bool:
    """Args:
        text: a role file's text, comments included.

    Returns:
        Whether the text runs a container or a compose project in any form.
    """
    readable = _JINJA_EXPRESSIONS.sub(f" {_UNREADABLE} ", stripped(text))
    tokens = [token for token in _TOKEN.findall(readable) if token.strip("-")]
    for index, token in enumerate(tokens):
        word = _command(token)
        if _MODULES.search(word) or _SDK_STARTS.search(token.lower()):
            return True
        window = [t.lower() for t in tokens[index + 1 : index + 1 + _REACH]]
        if word in _COMPOSE_WORDS and _STARTS & set(window):
            return True
        if word in _RUNNERS and _runs(window):
            return True
    return False


def _is_project(path: str, text: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    named = name.startswith(("compose", "docker-compose"))
    return named or COMPOSE_BASE in text or bool(_TOP_SERVICES.search(stripped(text)))


def static_findings(files: Mapping[str, str], networks: Mapping) -> list[Finding]:
    """Args:
        files: role-relative path to text of every ``TEXT_SUFFIXES`` file of
            the role under ``READ_DIRS``.
        networks: the role's parsed ``meta/networks.yml``.

    Returns:
        Every static reason the role cannot join a provider scope.
    """
    found = []
    if ((networks or {}).get("overlay") or {}).get("topology") == SHARED_NET:
        found.append(Finding(SHARED_NET))
    if ROLE_FILE_TEMPL_COMPOSE not in files:
        found.append(Finding(NO_COMPOSE))
    for path, text in sorted(files.items()):
        if path == ROLE_FILE_TEMPL_COMPOSE:
            continue
        if path.startswith(PROJECT_DIRS) and _is_project(path, text):
            found.append(Finding(SECOND_COMPOSE, path))
        elif starts_containers(text):
            found.append(Finding(FOREIGN_CONTAINER, path))
    return found


def declared(networks: Mapping) -> bool:
    """Args:
        networks: the role's parsed ``meta/networks.yml``.

    Returns:
        Whether it declares the role scopable.
    """
    return ((networks or {}).get("local") or {}).get(SCOPE_FLAG) is True


def role_findings(files: Mapping[str, str], networks: Mapping) -> list[Finding]:
    """Args:
        files: see :func:`static_findings`.
        networks: the role's parsed ``meta/networks.yml``.

    Returns:
        Every reason the role cannot join a provider scope, the declaration
        first.
    """
    undeclared = [] if declared(networks) else [Finding(UNDECLARED)]
    return undeclared + static_findings(files, networks)


def role_files(role: str) -> tuple[dict[str, str], Mapping]:
    """Args:
        role: the role id.

    Returns:
        Role-relative path to text of its ``TEXT_SUFFIXES`` files under
        ``READ_DIRS``, and its parsed ``meta/networks.yml``.
    """
    root = Path(PROJECT_ROOT) / "roles" / role
    prefix = str(root) + os.sep
    files = {}
    for path in iter_project_files(extensions=TEXT_SUFFIXES):
        if not path.startswith(prefix):
            continue
        relative = Path(path).relative_to(root).as_posix()
        if relative.startswith(READ_DIRS):
            files[relative] = read_text(path)
    networks = load_yaml_any(str(root / ROLE_FILE_META_NETWORKS), default_if_missing={})
    return files, networks or {}


def scope_role_refusals(roles: Iterable[str]) -> dict[str, list[str]]:
    """Args:
        roles: the role ids of ``scope.roles``.

    Returns:
        Role id to every reason it cannot join a provider scope.
    """
    result: dict[str, list[str]] = {}
    for role in roles:
        if not (Path(PROJECT_ROOT) / "roles" / role).is_dir():
            result[role] = [str(Finding(UNKNOWN))]
            continue
        files, networks = role_files(role)
        result[role] = [str(finding) for finding in role_findings(files, networks)]
    return result
