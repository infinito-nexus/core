"""The networks blocks of kubernetes mode, where a network is a namespace.

The pods of a role share its namespace, so ``default`` stands for it alone. A
network a role shares is named like the role and becomes NetworkPolicies in
:mod:`utils.kubernetes.policy`. ``x-consumers`` marks the one a role shares,
``x-provider`` the ones it joins; the translator refuses every network without a
mark, because it stands for no namespace. ``x-reader`` on ``default`` names the
role that reads the metrics of this one, with the service and the port. The
entries of ``meta/networks.yml`` that apply to swarm apply here too: both reach
a provider over its network, never over a port of the host.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from utils.modes import KUBERNETES
from utils.templating.vars import resolve_var

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from utils.networks.metrics import Reader

CONSUMERS = "x-consumers"
PROVIDER = "x-provider"
READER = "x-reader"
DOMAIN = "NETWORK_KUBERNETES_DOMAIN"


def cluster_domain(
    templar: Any, variables: Mapping[str, Any], deployment_mode: str
) -> str:
    """
    Args:
        templar: the plugin's templar, or None.
        variables: the variables of the play.
        deployment_mode: compose, swarm or kubernetes.

    Returns:
        The domain the name of every Service ends in, empty outside a cluster.
    """
    if deployment_mode != KUBERNETES:
        return ""
    return str(resolve_var(templar, variables.get(DOMAIN)) or "")


def _refuse(what: str, names: Iterable[str]) -> None:
    for name in names:
        raise ValueError(f"{what} {name!r} has no counterpart in kubernetes mode yet")


def kubernetes_compose_networks(
    role: str,
    joined: Iterable[str],
    consumers: Iterable[str],
    isolated: Iterable[str] = (),
    reader: Reader | None = None,
) -> str:
    """
    Args:
        role: the role the compose file belongs to.
        joined: the roles whose network it joins, itself included when it
            shares one.
        consumers: the roles that join the network it shares.
        isolated: the internal networks the caller asks for.
        reader: who reads the metrics of the role.

    Returns:
        The top-level ``networks:`` block. ValueError when the caller asks for
        something a pod network does not give.
    """
    _refuse("internal network", isolated)
    lines = ["networks:", "  default: {}"]
    if reader:
        lines[1:] = ["  default:", f"    {READER}: {json.dumps(asdict(reader))}"]
    for name in sorted(set(joined)):
        lines.append(f"  {name}:")
        lines.append(
            f"    {CONSUMERS}: [{', '.join(consumers)}]"
            if name == role
            else f"    {PROVIDER}: true"
        )
    return "\n".join(lines)


def kubernetes_container_networks(
    joined: Iterable[str], isolated: Iterable[str] = (), aliases: Iterable[str] = ()
) -> str:
    """
    Args:
        joined: the roles whose network the service joins.
        isolated: the internal networks the caller asks for.
        aliases: the extra names the caller asks for.

    Returns:
        The ``networks:`` attachment of the service. ValueError when the caller
        asks for something a pod network does not give.
    """
    _refuse("internal network", isolated)
    _refuse("network alias", aliases)
    return "\n".join(
        [
            "networks:",
            "  default: {}",
            *(f"  {name}: {{}}" for name in sorted({*joined})),
        ]
    )
