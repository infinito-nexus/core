"""Filters for the namespaces an administrator creates in the cluster.

Usage:

    {{ group_names | kubernetes_roles }}
    {{ ['svc-ai-tika'] | kubernetes_namespaces }}
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.kubernetes.model import namespace_labels
from utils.modes import KUBERNETES
from utils.roles.deploy import role_has_stack
from utils.roles.meta_lookup import get_role_mode_enabled

if TYPE_CHECKING:
    from collections.abc import Iterable


def kubernetes_roles(names: Iterable[str]) -> list[str]:
    """
    Args:
        names: role ids.

    Returns:
        Those that run containers and are enabled for Kubernetes, sorted.
    """
    roles = PROJECT_ROOT / "roles"
    return sorted(
        name
        for name in names
        if role_has_stack(roles / name)
        and get_role_mode_enabled(roles / name, mode=KUBERNETES)
    )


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
