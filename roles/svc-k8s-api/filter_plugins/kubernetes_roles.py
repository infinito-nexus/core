"""Filters for the namespaces an administrator creates in the cluster.

Usage:

    {{ group_names | kubernetes_roles }}
    {{ ['svc-ai-tika'] | kubernetes_namespaces }}
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.kubernetes.model import namespace_labels
from utils.kubernetes.roles import kubernetes_roles
from utils.roles.meta_lookup import get_role_needs_own_cluster

if TYPE_CHECKING:
    from collections.abc import Iterable


def customer_roles(names: Iterable[str]) -> list[str]:
    """
    Args:
        names: role ids.

    Returns:
        Those that run containers and are enabled for the cluster of a customer,
        sorted.
    """
    roles = PROJECT_ROOT / "roles"
    return [
        name
        for name in kubernetes_roles(names)
        if not get_role_needs_own_cluster(roles / name)
    ]


def kubernetes_namespaces(names: Iterable[str]) -> dict[str, dict[str, str]]:
    """
    Args:
        names: the roles that get a namespace.

    Returns:
        The labels of each namespace by its name, sorted.
    """
    return {name: namespace_labels(name) for name in sorted(names)}


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "kubernetes_namespaces": kubernetes_namespaces,
            "kubernetes_roles": customer_roles,
        }
