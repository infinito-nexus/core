from __future__ import annotations

from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_tagged
from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion

if TYPE_CHECKING:
    from pathlib import Path

INVENTORY_SUFFIXES = (".yml", ".yaml")


def _walk(name: str, node: object, groups: dict[str, set[str]]) -> set[str]:
    node = node if isinstance(node, dict) else {}
    hosts = set(node.get("hosts") or {})
    for child, child_node in (node.get("children") or {}).items():
        hosts |= _walk(str(child), child_node, groups)
    groups[name] = groups.get(name, set()) | hosts
    return hosts


def _files(path: Path) -> list[Path]:
    if path.is_dir():
        return sorted(
            p for p in path.glob("*") if p.is_file() and p.suffix in INVENTORY_SUFFIXES
        )
    return [path]


def load_groups(path: Path) -> dict[str, set[str]]:
    """Args:
        path: a YAML inventory file, or a directory whose top-level
            ``*.yml``/``*.yaml`` files are YAML inventories (``host_vars/``
            and ``group_vars/`` are not read).

    Returns:
        Group name to every host it holds, its child groups' hosts included.
        A role's group is named after the role id.
    """
    groups: dict[str, set[str]] = {}
    for file in _files(path):
        loaded = load_yaml_tagged(str(file))
        if not isinstance(loaded, dict):
            continue
        for name, node in loaded.items():
            _walk(str(name), node, groups)
    return groups


def inventory_criterion(
    role: str, groups: dict[str, set[str]], source: str
) -> Criterion:
    """Args:
        role: the role id.
        groups: the production inventory as :func:`load_groups` returns it.
        source: the inventory path, as the report names it.

    Returns:
        The ``production-inventory`` criterion: met when the role's group
        holds at least one production host.
    """
    hosts = sorted(groups.get(role, set()))
    link = (f"{source}#{role}",)
    if hosts:
        return Criterion(
            "production-inventory",
            MET,
            f"enabled on {', '.join(hosts)} in the production inventory",
            link,
        )
    return Criterion(
        "production-inventory",
        FAILED,
        "enabled on no host of the production inventory",
        link,
    )
