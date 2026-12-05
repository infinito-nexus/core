from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

SWARM = "swarm"
COMPOSE = "compose"
ACTIVE = "active"


def swarm_workspace_findings(
    swarm_state: str,
    swarm_nodes: Iterable[str],
    deployment_mode: str,
    inventory_nodes: Iterable[str],
) -> list[str]:
    """Args:
    swarm_state: ``Swarm.LocalNodeState`` of ``container info`` on the stack host.
    swarm_nodes: the hostnames ``container node ls`` lists there, empty off swarm.
    deployment_mode: ``DEPLOYMENT_MODE`` as the workspace inventory resolves it.
    inventory_nodes: the hosts of ``svc-swarm-node`` in that inventory.

    Returns:
        One message per way the inventory misreads the platform: a deployment
        mode other than the one the stack host runs, and each swarm node a
        swarm path would delegate to by its hostname that the inventory lacks.
    """
    platform_mode = SWARM if str(swarm_state).strip() == ACTIVE else COMPOSE
    mode = str(deployment_mode).strip()
    findings = []
    if mode != platform_mode:
        findings.append(
            f"the platform runs {platform_mode} while the inventory resolves DEPLOYMENT_MODE "
            f"{mode}; list every swarm node of the platform in svc-swarm-node"
        )
    if platform_mode == SWARM:
        listed = {str(node).strip() for node in inventory_nodes}
        missing = sorted(
            {str(node).strip() for node in swarm_nodes if str(node).strip()} - listed
        )
        if missing:
            findings.append(
                f"the swarm nodes {', '.join(missing)} are missing from the inventory, "
                "so a task delegated to the node of a service reaches no host"
            )
    return findings


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"swarm_workspace_findings": swarm_workspace_findings}
