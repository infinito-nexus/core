from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.modes import KUBERNETES
from utils.roles.applications.config import get
from utils.roles.deploy import role_has_stack
from utils.roles.meta_lookup import get_role_mode_enabled

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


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


def sandboxed_roles(names: Iterable[str], applications: Mapping[str, Any]) -> list[str]:
    """
    Args:
        names: role ids.
        applications: the merged configuration of every role.

    Returns:
        Those whose pods start in the sandbox runtime, sorted. A role names it
        with its service ``kata``, whose switch counts outside a cluster only, or
        starts the pods of agents itself, as ``agents.pods`` of a service says.
    """

    def needs(name: str) -> bool:
        services = get(applications, name, "services", strict=False) or {}
        return "kata" in services or any(
            get(applications, name, f"services.{service}.agents.pods", strict=False)
            for service in services
        )

    return sorted(filter(needs, names))
