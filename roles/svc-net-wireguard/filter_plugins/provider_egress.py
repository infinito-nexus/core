from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError

from utils.networks.wireguard_provider import plan, violations
from utils.networks.wireguard_provider_check import gateway_findings
from utils.networks.wireguard_provider_roles import scope_role_refusals


def provider_violations(
    profile: Any,
    private_key: Any,
    preshared_key: Any,
    interface: Any,
    meshes: Any,
    role_subnets: Any,
    mesh_pool: Any,
    internal_cidrs: Any,
    dns_port: Any,
) -> list[str]:
    """Args:
    profile: ``networks.provider``.
    private_key: the ``provider_private_key`` credential.
    preshared_key: the ``provider_preshared_key`` credential.
    interface: the provider interface name.
    meshes: mesh name to this host's own interface on it.
    role_subnets: role id of ``scope.roles`` to its local subnet.
    mesh_pool: ``NETWORK_MESH_POOL``.
    internal_cidrs: ``NETWORK_INTERNAL_CIDRS``.
    dns_port: the DNS port.
    """
    subnets = dict(role_subnets or {})
    return violations(
        profile,
        private_key=private_key,
        preshared_key=preshared_key,
        interface=str(interface),
        meshes=dict(meshes or {}),
        role_subnets=subnets,
        role_refusals=scope_role_refusals(str(role) for role in subnets),
        mesh_pool=str(mesh_pool),
        internal_cidrs=list(internal_cidrs),
        dns_port=int(dns_port),
    )


def provider_plan(
    profile: Any, meshes: Any, role_subnets: Any, local_v4: Any
) -> dict[str, Any]:
    """Args:
    profile: ``networks.provider``, already free of violations.
    meshes: mesh name to this host's own interface on it.
    role_subnets: role id of ``scope.roles`` to its local subnet.
    local_v4: the destinations a reply of the scope may return to.
    """
    try:
        return plan(
            profile,
            meshes=dict(meshes or {}),
            role_subnets=dict(role_subnets or {}),
            local_v4=list(local_v4),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise AnsibleFilterError(f"provider_plan: {exc}") from exc


def provider_gateway_findings(containers: Any, own_networks: Any) -> list[str]:
    """Args:
    containers: the parsed container inspection of the scope's containers.
    own_networks: the network names of ``scope.roles``.
    """
    return gateway_findings(containers, [str(net) for net in own_networks])


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "provider_violations": provider_violations,
            "provider_plan": provider_plan,
            "provider_gateway_findings": provider_gateway_findings,
        }
