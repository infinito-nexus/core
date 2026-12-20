from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.cache import ROLES_DIR

if TYPE_CHECKING:
    from pathlib import Path


def hook_roles(roles_dir: Path, point: str) -> list[str]:
    """
    Args:
        roles_dir: the repository's ``roles`` directory.
        point: the hook point name, e.g. ``constructor``.

    Returns:
        Role names with ``tasks/hooks/<point>.yml``, sorted by name.
    """
    return sorted(
        hook.relative_to(roles_dir).parts[0]
        for hook in roles_dir.glob(f"*/tasks/hooks/{point}.yml")
    )


class LookupModule(LookupBase):
    """
    Args:
        terms: exactly one hook point, e.g. ``constructor``.

    Returns:
        The roles that ship ``tasks/hooks/<point>.yml``, sorted by name.

    Raises:
        AnsibleError: not exactly one hook point is given.
    """

    def run(
        self, terms, variables: dict[str, Any] | None = None, **kwargs
    ) -> list[str]:
        if len(terms) != 1:
            raise AnsibleError("lookup('stage_hooks') takes exactly one hook point.")
        return hook_roles(ROLES_DIR, str(terms[0]).strip())
