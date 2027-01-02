"""Pin the IP flavor of a new inventory in the host_vars of its host.

The repository's ``group_vars/all`` ships ``NETWORK_IP_FAMILIES`` as the
``legacy`` ``[ipv4]``, and as playbook group vars it outranks every inventory
group var, so only host_vars can carry ``standard``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.preflight.families import FLAVORS

if TYPE_CHECKING:
    from pathlib import Path

FAMILIES_VAR = "NETWORK_IP_FAMILIES"
STANDARD = next(list(key) for key, name in FLAVORS.items() if name == "standard")


def ensure_flavor(host_vars_file: Path, new_inventory: bool) -> list[str]:
    """Give the host of a new inventory the ``standard`` flavor.

    A flavor the host already holds stays. The host of an existing inventory
    gets none, so it keeps the ``legacy`` default of ``group_vars/all``.

    Args:
        host_vars_file: ``<inventory>/host_vars/<host>.yml`` of the provisioned
            host.
        new_inventory: the inventory file did not exist before this run.

    Returns:
        The families the host holds afterwards, empty when it holds none.
    """
    document = load_document(host_vars_file)
    held = document.get(FAMILIES_VAR)
    if held:
        return [str(family) for family in held]
    if not new_inventory:
        return []
    document[FAMILIES_VAR] = list(STANDARD)
    dump_document(host_vars_file, document)
    return list(STANDARD)
