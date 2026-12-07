"""Pin the private IPv6 /48 of a deployment in the host_vars of its hosts.

The repository's ``group_vars/all`` ships ``NETWORK_ULA_PREFIX`` empty, and as
playbook group vars it outranks every inventory group var, so only host_vars
can carry the generated value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.networks.ula import generate_ula_prefix

if TYPE_CHECKING:
    from pathlib import Path

ULA_VAR = "NETWORK_ULA_PREFIX"


def _held_prefix(host_vars_file: Path) -> str:
    value = load_document(host_vars_file).get(ULA_VAR)
    return str(value).strip() if value else ""


def ensure_ula_prefix(host_vars_file: Path) -> str:
    """Give the host the deployment's ``NETWORK_ULA_PREFIX``.

    A value the host already holds stays. Otherwise the host takes the prefix
    a sibling host of the same inventory holds, so one deployment keeps one
    /48, and only an inventory without any gets a freshly generated one.

    Args:
        host_vars_file: ``<inventory>/host_vars/<host>.yml`` of the provisioned
            host.

    Returns:
        The prefix the host holds afterwards.
    """
    own = _held_prefix(host_vars_file)
    if own:
        return own
    siblings = sorted(
        path
        for path in host_vars_file.parent.glob("*.yml")
        if path.resolve() != host_vars_file.resolve()
    )
    held = [prefix for prefix in map(_held_prefix, siblings) if prefix]
    prefix = held[0] if held else generate_ula_prefix()
    document = load_document(host_vars_file)
    document[ULA_VAR] = prefix
    dump_document(host_vars_file, document)
    return prefix
