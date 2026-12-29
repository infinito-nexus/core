from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import yaml

from cli.administration.roles.manifest import read_registered_declarations
from utils.cache.yaml import dump_yaml_str, load_yaml_str
from utils.roles.categories import FILE_META_CATEGORIES, role_name_error
from utils.roles.custom import CUSTOM_KEY, FORK_KEY, SOURCE_KEY

from .transport import RECURRENCE_RULE, recurs_in_escaped

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

ENVIRONMENT = "custom-roles"
DECLARATION_NAME = "CUSTOM_ROLES_DECLARATION"
CLIENT_ID_NAME = "CUSTOM_ROLES_APP_CLIENT_ID"
PRIVATE_KEY_NAME = "CUSTOM_ROLES_APP_PRIVATE_KEY"
INVENTORY_FILE = "devices.yml"
DECLARATION_DIR = "group_vars"
DECLARATION_FILE = "all.yml"
WITHHELD = "***"

_GITHUB_URL = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})/"
    r"(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?$"
)
_URLISH = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+|[\w.-]+@[\w.-]+:\S+")
_COMMIT = re.compile(r"\b(?:[0-9a-f]{64}|[0-9a-f]{40})\b")
_SOURCE_FIELDS = ("url", "version", "path")


class DeclarationError(Exception):
    pass


@dataclass(frozen=True)
class Prepared:
    """
    Args:
        inventory: the inventory file the pull reads.
        roles: the declared custom roles, sorted.
        owner: the GitHub account every declared repository belongs to,
            compared without case, spelled as its first declaration writes it.
        repositories: the declared repository names under ``owner``, sorted.
        masks: every value the run log must never show.
    """

    inventory: Path
    roles: tuple[str, ...]
    owner: str
    repositories: tuple[str, ...]
    masks: tuple[str, ...]


def github_repository(url: str) -> tuple[str, str] | None:
    """
    Args:
        url: a ``source.url`` value.

    Returns:
        ``(owner, repository)`` of an HTTPS GitHub URL, else ``None``.
    """
    match = _GITHUB_URL.match(url)
    return (match["owner"], match["repo"]) if match else None


def masks_of(data: object, own_owner: str) -> tuple[str, ...]:
    """
    Args:
        data: the parsed secret.
        own_owner: the owner of the repository the run belongs to; it is
            public already and stays visible.

    Returns:
        Every source value the run log must hide, each line of a
        multi-line one and the last component of a ``path``, longest first;
        a value equal to a declared role name stays visible.
    """
    found = {mask for _group, _field, mask in _masked_sources(data, own_owner)}
    return tuple(sorted(found, key=lambda value: (-len(value), value)))


def _masked_sources(data: object, own_owner: str) -> Iterator[tuple[str, str, str]]:
    apps = data.get("applications") if isinstance(data, dict) else None
    if not isinstance(apps, dict):
        return
    visible = {str(group) for group in apps} | {own_owner}
    for group, conf in apps.items():
        source = conf.get(SOURCE_KEY) if isinstance(conf, dict) else None
        if not isinstance(source, dict):
            continue
        for field in _SOURCE_FIELDS:
            value = source.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            lines = (line.strip() for line in re.split(r"[\r\n]", value))
            found = {value, *(line for line in lines if line)}
            if field == "url" and (repository := github_repository(value)):
                owner, repo = repository
                found |= {f"{owner}/{repo}", owner, repo}
            if field == "path":
                found |= {PurePosixPath(line).name for line in set(found)} - {""}
            for mask in sorted(found - visible):
                yield str(group), field, mask


def _refuse_recurring_masks(text: str, data: dict, own_owner: str) -> None:
    for number, line in enumerate(text.split("\n"), start=1):
        if recurs_in_escaped(line):
            raise DeclarationError(
                f"line {number} of {DECLARATION_NAME}: the runner masks every line "
                f"of the secret, and {RECURRENCE_RULE}; write the declaration in "
                "YAML block style"
            )
    for group, field, mask in _masked_sources(data, own_owner):
        if recurs_in_escaped(mask):
            raise DeclarationError(
                f"{group}: source.{field} cannot be masked safely: {RECURRENCE_RULE}"
            )


def redact(text: str, masks: Iterable[str]) -> str:
    """
    Args:
        text: a message about the declaration or its pull.
        masks: the values :func:`masks_of` returned.

    Returns:
        *text* with every mask, URL and commit SHA withheld.
    """
    for mask in sorted(set(masks), key=len, reverse=True):
        text = text.replace(mask, WITHHELD)
    text = _URLISH.sub(WITHHELD, text)
    return _COMMIT.sub(WITHHELD, text)


def parse(text: str) -> dict:
    """
    Args:
        text: the secret's YAML.

    Returns:
        The parsed secret, holding custom-role declarations only.

    Raises:
        DeclarationError: naming the group or the line at fault, never a value.
    """
    if not text.strip():
        raise DeclarationError(
            f"{DECLARATION_NAME} is empty or not set in the {ENVIRONMENT} environment"
        )
    try:
        data = load_yaml_str(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark is not None else ""
        raise DeclarationError(f"{DECLARATION_NAME} is invalid YAML{where}") from None
    if not isinstance(data, dict) or set(data) != {"applications"}:
        raise DeclarationError(
            f"{DECLARATION_NAME} must hold exactly one top-level key, applications"
        )
    apps = data["applications"]
    if not isinstance(apps, dict) or not apps:
        raise DeclarationError(f"applications in {DECLARATION_NAME} declares no role")
    for position, (group, conf) in enumerate(apps.items(), start=1):
        name = str(group)
        if role_name_error(name):
            raise DeclarationError(
                f"group {position} of applications in {DECLARATION_NAME} is no role "
                f"name; rename it to <category>-<entity> with a category of "
                f"{FILE_META_CATEGORIES}, e.g. web-app-<entity>"
            )
        if isinstance(conf, dict) and FORK_KEY in conf:
            raise DeclarationError(
                f"{name}: {DECLARATION_NAME} declares private roles only; CI runs an "
                f"official role from its pin, never from a {FORK_KEY}"
            )
        if not isinstance(conf, dict) or conf.get(CUSTOM_KEY) is not True:
            raise DeclarationError(f"{name}: {DECLARATION_NAME} must set custom: true")
    return data


def prepare(text: str, directory: Path, roles_dir: Path, own_owner: str) -> Prepared:
    """
    Args:
        text: the secret's YAML.
        directory: a private directory outside the checkout; created, or
            narrowed, to 0700; refused when it is a symbolic link.
        roles_dir: the core ``roles/`` the custom roles are placed in.
        own_owner: the owner of the repository the run belongs to, as
            :func:`masks_of` takes it.

    Returns:
        The inventory written 0600 into fresh files, checked the way the pull
        reads it.

    Raises:
        DeclarationError: naming the group, field or line at fault, never a
            source value.
    """
    data = parse(text)
    _refuse_recurring_masks(text, data, own_owner)
    masks = masks_of(data, own_owner)
    for private in (directory, directory / DECLARATION_DIR):
        if private.is_symlink():
            raise DeclarationError(
                f"{private.name} is a symbolic link; the declaration is never "
                "written through one"
            )
        private.mkdir(mode=0o700, parents=True, exist_ok=True)
        private.chmod(0o700)
    _write_private(directory / INVENTORY_FILE, "all: {}\n")
    _write_private(
        directory / DECLARATION_DIR / DECLARATION_FILE,
        dump_yaml_str(data, sort_keys=True),
    )
    inventory = directory / INVENTORY_FILE
    declared, errors = read_registered_declarations(inventory, roles_dir)
    if errors:
        raise DeclarationError(redact("\n".join(errors), masks))
    owners: dict[str, str] = {}
    owned: dict[str, list[str]] = {}
    repositories: set[str] = set()
    for group, source in sorted(declared.items()):
        repository = github_repository(source.url)
        if repository is None:
            raise DeclarationError(
                f"{group}: source.url must be an https://github.com/<owner>/<repo> URL; "
                "the run's token reaches GitHub only"
            )
        owners.setdefault(repository[0].lower(), repository[0])
        owned.setdefault(repository[0].lower(), []).append(group)
        repositories.add(repository[1])
    if len(owners) != 1:
        raise DeclarationError(
            f"{DECLARATION_NAME} spans more than one GitHub owner; one installation "
            "token covers one owner. The roles of each owner: "
            f"{' / '.join(', '.join(groups) for groups in owned.values())}"
        )
    return Prepared(
        inventory=inventory,
        roles=tuple(sorted(declared)),
        owner=next(iter(owners.values())),
        repositories=tuple(sorted(repositories)),
        masks=masks,
    )


def _write_private(path: Path, text: str) -> None:
    path.unlink(missing_ok=True)
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
