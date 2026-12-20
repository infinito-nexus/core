"""Throwaway role repositories, inventories and core roles/ trees for the pull tests."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_VARS_MAIN,
)

if TYPE_CHECKING:
    from pathlib import Path

ROLE = "web-app-cst-demo"
ROLE_PATH = f"ansible/roles/{ROLE}"


def write(path: Path, text: str) -> Path:
    """Write *text* to *path*, creating its parents.

    Args:
        path: the file.
        text: its content.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def local_role(root: Path, group: str) -> Path:
    """A checkout without Git history that holds the role *group* under ansible/roles/.

    Args:
        root: directory the checkout is created in.
        group: the role's group and application_id.
    """
    checkout = root / f"{group}-checkout"
    write(checkout / "ansible/roles" / group / ROLE_FILE_META_MAIN, "galaxy_info: {}\n")
    write(
        checkout / "ansible/roles" / group / ROLE_FILE_VARS_MAIN,
        f"application_id: {group}\n",
    )
    return checkout


def inventory(root: Path, groups: list[str], applications: dict) -> Path:
    """An inventory whose host joins *groups* and whose host_vars set *applications*.

    Args:
        root: directory the inventory is created in.
        groups: inventory groups ``localhost`` joins.
        applications: the host_vars ``applications`` block.
    """
    write(
        root / "host_vars/localhost.yml",
        json.dumps({"applications": applications}),
    )
    children = {group: {"hosts": {"localhost": {}}} for group in groups}
    return write(root / "devices.yml", json.dumps({"all": {"children": children}}))


def declaration(
    url: str, version: str | None = "v1.0.0", path: str = ROLE_PATH
) -> dict:
    """The ``applications.<group>`` block that declares a custom role.

    Args:
        url: ``source.url``.
        version: ``source.version``; ``None`` leaves it out.
        path: ``source.path``.
    """
    source = {"url": url, "path": path}
    if version is not None:
        source["version"] = version
    return {"custom": True, "source": source}


def roles_dir(root: Path, *in_tree: str) -> Path:
    """A core roles/ holding the given in-tree role directories.

    Args:
        root: directory the roles/ is created in.
        in_tree: names of in-tree roles to create.
    """
    roles = root / "roles"
    roles.mkdir(parents=True)
    for name in in_tree:
        (roles / name).mkdir()
    return roles
