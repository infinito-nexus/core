"""Pin the private IPv6 /48 of a deployment in the host_vars of its hosts.

The repository's ``group_vars/all`` ships ``NETWORK_ULA_PREFIX`` empty, and as
playbook group vars it outranks every inventory group var, so only host_vars
can carry the generated value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.networks.ula import generate_ula_prefix, ula_prefix_error

if TYPE_CHECKING:
    from pathlib import Path

ULA_VAR = "NETWORK_ULA_PREFIX"


def _held_prefix(host_vars_file: Path) -> str:
    value = load_document(host_vars_file).get(ULA_VAR)
    return str(value).strip() if value else ""


def ensure_ula_prefix(host_vars_file: Path) -> str:
    """Give the host the deployment's ``NETWORK_ULA_PREFIX``.

    A value the host already holds stays. Otherwise the host takes the prefix
    a sibling host of the same inventory holds, in ``host_vars/<host>.yml`` or
    ``host_vars/<host>/*.yml``, so one deployment keeps one /48, and only an
    inventory without any gets a freshly generated one.

    Args:
        host_vars_file: ``<inventory>/host_vars/<host>.yml`` of the provisioned
            host.

    Returns:
        The prefix the host holds afterwards.

    Raises:
        ValueError: the sibling prefix the host would take is no valid
            deployment ULA; the message names the file holding it.
    """
    own = _held_prefix(host_vars_file)
    if own:
        return own
    host_vars = host_vars_file.parent
    siblings = sorted(
        path
        for path in [*host_vars.glob("*.yml"), *host_vars.glob("*/*.yml")]
        if path.resolve() != host_vars_file.resolve()
    )
    held = [(path, prefix) for path in siblings if (prefix := _held_prefix(path))]
    if held:
        source, prefix = held[0]
        error = ula_prefix_error(prefix)
        if error:
            raise ValueError(f"{source}: {error}")
    else:
        prefix = generate_ula_prefix()
    document = load_document(host_vars_file)
    document[ULA_VAR] = prefix
    dump_document(host_vars_file, document)
    return prefix
