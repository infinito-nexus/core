from __future__ import annotations

import io
from contextlib import suppress
from typing import TYPE_CHECKING, Any

import yaml
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from cli.administration.inventory.ruamel_io import (
    as_commented_map,
    dump_document,
    load_document,
    round_trip_yaml,
)

if TYPE_CHECKING:
    from pathlib import Path

RENAMED_USER_KEYS: dict[str, str] = {
    "web-app-grafana-breakglass": "grafana-breakglass",
    "web-app-mobilizon-atmo-bridge": "atmo-bridge",
    "web-app-openpost-breakglass": "openpost-breakglass",
    "web-app-pretix-breakglass": "pretix-breakglass",
    "web-app-semaphore-breakglass": "breakglass-admin",
    "web-app-wazuh-dashboard": "kibanaserver",
}

RETIRED_USER_KEYS: tuple[str, ...] = ("web-app-wazuh-api", "wazuh-wui")

MIGRATION_COMMAND = "infinito administration inventory provision <inventory_dir>"


def _load_users(host_vars_file: Path) -> tuple[Any, Any]:
    if not host_vars_file.exists():
        return {}, {}
    document = load_document(host_vars_file)
    users = document.get("users")
    return document, users if hasattr(users, "items") else {}


def migrate_user_keys(host_vars_file: Path) -> list[str]:
    """
    Args:
        host_vars_file: the inventory file whose ``users`` mapping is migrated.

    Returns:
        The old keys that were moved; empty when the file needed nothing.

    Raises:
        SystemExit: the file holds both the old and the new key of a rename.
    """
    document, users = _load_users(host_vars_file)
    clashes = [
        f"users.{old} and users.{new}"
        for old, new in RENAMED_USER_KEYS.items()
        if old in users and new in users
    ]
    if clashes:
        raise SystemExit(
            f"{host_vars_file} holds both keys of a renamed user: "
            f"{'; '.join(clashes)}. Keep the entry you want under the new key "
            "and delete the old one."
        )

    moved = [old for old in RENAMED_USER_KEYS if old in users]
    for old in moved:
        position = list(users).index(old)
        users.insert(position, RENAMED_USER_KEYS[old], users.pop(old))
    if moved:
        dump_document(host_vars_file, document)
    return moved


def _dumped(document: CommentedMap) -> str:
    buffer = io.StringIO()
    round_trip_yaml().dump(document, buffer)
    return buffer.getvalue()


def _values(text: str) -> str:
    """
    Args:
        text: a YAML document.

    Returns:
        The document with its tags and values, without its comments.
    """
    return yaml.serialize(yaml.compose(text))


def _cut_entries(text: str, keys: list[str]) -> CommentedMap:
    """
    Args:
        text: an inventory with a ``users`` mapping.
        keys: the ``users`` entries whose lines are cut.

    Returns:
        The document without these lines; comments and blank lines behind
        them stay.

    Raises:
        YAMLError: the remaining lines are no YAML document.
    """
    users = round_trip_yaml().load(text)["users"]
    lines = text.split("\n")
    cut: set[int] = set()
    for key in keys:
        start, column = users.lc.key(key)
        end = start
        for number in range(start + 1, len(lines)):
            content = lines[number].lstrip()
            if not content:
                continue
            if len(lines[number]) - len(content) > column:
                end = number
            elif not content.startswith("#"):
                break
        cut.update(range(start, end + 1))
    document = as_commented_map(
        round_trip_yaml().load(
            "\n".join(line for number, line in enumerate(lines) if number not in cut)
        )
    )
    if document.get("users") is None:
        document["users"] = CommentedMap()
    return document


def remove_retired_users(host_vars_file: Path) -> list[str]:
    """
    Args:
        host_vars_file: the inventory file whose ``users`` mapping is cleaned.

    Returns:
        The keys that were removed because no role declares them any more;
        empty when the file needed nothing. Comments behind a removed entry
        stay unless cutting its lines would change another value.
    """
    document, users = _load_users(host_vars_file)
    removed = [key for key in RETIRED_USER_KEYS if key in users]
    if not removed:
        return removed
    before = _dumped(document)
    for key in removed:
        del users[key]
    with suppress(YAMLError, yaml.YAMLError):
        commented = _cut_entries(before, removed)
        if _values(_dumped(commented)) == _values(_dumped(document)):
            document = commented
    dump_document(host_vars_file, document)
    return removed
