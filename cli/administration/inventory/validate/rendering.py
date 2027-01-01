"""The variables of a host as Ansible resolves them outside a deploy."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.parsing.vault import EncryptedString
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.template import Templar
from ansible.utils.vars import merge_hash
from ansible.vars.manager import VariableManager

from utils import PROJECT_ROOT
from utils.env.runtime import mem_total_mb

from .loaders import load_yaml_file

if TYPE_CHECKING:
    from pathlib import Path

VAULTED = "vaulted"
MERGED_AT_START = ("networks", "service_provider")


def inventory_sources(root: Path, inventory_file: str | None) -> list[str]:
    if inventory_file:
        return [str(inventory_file)]
    loaded = ((path, load_yaml_file(path)) for path in sorted(root.glob("*.yml")))
    return [
        str(path)
        for path, data in loaded
        if isinstance(data, dict) and isinstance(data.get("all"), dict)
    ]


def _without_vault(value: Any) -> Any:
    if isinstance(value, EncryptedString):
        return VAULTED
    if isinstance(value, dict):
        return {key: _without_vault(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_vault(item) for item in value]
    return value


def host_templar(
    loader: DataLoader,
    variables: dict[str, Any],
    role_vars: dict[str, Any],
    applications: list[str],
) -> Templar:
    """
    Args:
        loader: the loader the inventory was read with.
        variables: the variables Ansible resolves for one host.
        role_vars: the ``vars/main.yml`` of the role a check reads, or none.
        applications: the applications the deploy is limited to, empty for a
            deploy of the whole server.

    Returns:
        A templar over those variables, the ones in ``MERGED_AT_START`` laid
        over their defaults as ``tasks/utils/constructor/variables.yml`` does.
    """
    declared = _without_vault(variables)
    merged = {
        name: merge_hash(
            declared.get(f"defaults_{name}") or {}, declared.get(name) or {}
        )
        for name in MERGED_AT_START
    }
    scope = {
        **declared,
        **role_vars,
        **merged,
        "APPLICATIONS_WHITELIST": applications,
        "ansible_facts": {
            "processor_vcpus": os.cpu_count(),
            "memtotal_mb": mem_total_mb(),
        },
    }
    return Templar(loader=loader, variables=scope)


def read_inventory(
    sources: list[str], limit: str | None
) -> tuple[DataLoader, InventoryManager, VariableManager]:
    """
    Args:
        sources: the inventory files, see :func:`inventory_sources`.
        limit: the host pattern the deploy is limited to; ``None`` keeps
            every host.

    Returns:
        The loader, the inventory and its variables, the plugins of the
        repository loaded.
    """
    lookup_loader.add_directory(str(PROJECT_ROOT / "plugins" / "lookup"))
    filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))
    loader = DataLoader()
    loader.set_basedir(str(PROJECT_ROOT))
    inventory = InventoryManager(loader=loader, sources=sources)
    manager = VariableManager(loader=loader, inventory=inventory)
    inventory.subset(limit)
    return loader, inventory, manager
