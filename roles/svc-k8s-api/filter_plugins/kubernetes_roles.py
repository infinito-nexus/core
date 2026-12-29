"""Filters for the namespaces an administrator creates in the cluster.

Usage:

    {{ group_names | kubernetes_roles }}
    {{ ['svc-ai-tika'] | kubernetes_namespaces }}
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import namespace_labels
from utils.kubernetes.roles import kubernetes_roles

if TYPE_CHECKING:
    from collections.abc import Iterable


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
            "kubernetes_roles": kubernetes_roles,
        }
