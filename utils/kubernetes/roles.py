from __future__ import annotations

from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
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
