"""The one definition of the deployment modes.

Every lookup, filter, CLI, lint and workflow helper reads the mode set from
here. ``group_vars/all/18_swarm.yml`` resolves which of them an inventory runs.
"""

from __future__ import annotations

COMPOSE = "compose"
SWARM = "swarm"
KUBERNETES = "kubernetes"
HOST = "host"

STACK_MODES: tuple[str, ...] = (COMPOSE, SWARM, KUBERNETES)
"""The modes a role with a container stack of its own can be deployed in."""

CLUSTER_MODES: tuple[str, ...] = (SWARM, KUBERNETES)
"""The stack modes that spread a role over several servers."""

LOCAL_STACK_MODES: tuple[str, ...] = (COMPOSE, SWARM)
"""The stack modes a developer machine deploys; Kubernetes runs in CI only."""

MODES: tuple[str, ...] = (*STACK_MODES, HOST)
"""Every mode a role may toggle, and the mode axis of the CI deploy matrix;
``host`` is for roles without a stack."""

OPT_IN_MODES: frozenset[str] = frozenset({KUBERNETES})
"""Modes a role supports only when it says so. A role from an external
repository that predates the mode stays undeployed there instead of failing."""


MARKER_GROUPS: dict[str, frozenset[str]] = {
    SWARM: frozenset({"svc-swarm-node", "svc-swarm-manager"}),
    KUBERNETES: frozenset({"svc-k3s-member", "svc-k3s-server", "svc-k8s-api"}),
}
"""The inventory groups that only a deploy in this cluster mode has. One host in
a Kubernetes group already puts the whole inventory into that mode."""


def require_stack_mode(mode: object) -> str:
    """
    Args:
        mode: the rendered ``DEPLOYMENT_MODE``.

    Returns:
        The mode, stripped.

    Raises:
        ValueError: the value names no stack mode.
    """
    name = str(mode).strip()
    if name not in STACK_MODES:
        raise ValueError(
            f"unknown DEPLOYMENT_MODE {name!r}; expected one of {', '.join(STACK_MODES)}"
        )
    return name


def require_arm(mode: object, arms: tuple[str, ...], where: str) -> str:
    """
    Args:
        mode: the rendered ``DEPLOYMENT_MODE``.
        arms: the modes the caller has a branch for.
        where: the lookup or filter that branches, for the message.

    Returns:
        The mode, stripped.

    Raises:
        ValueError: the mode is unknown, or the caller has no branch for it.
    """
    name = require_stack_mode(mode)
    if name not in arms:
        raise ValueError(
            f"{where} has no branch for deployment mode {name!r}; it covers {', '.join(arms)}"
        )
    return name
