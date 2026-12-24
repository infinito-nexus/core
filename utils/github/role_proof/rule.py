from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.deploy import role_deploy_modes
from utils.roles.meta_lookup import get_role_test_skips
from utils.roles.required_by_coverage import role_is_invokable

if TYPE_CHECKING:
    from pathlib import Path


def needs_own_test(role: str, *, root: Path, new_categories: bool) -> bool:
    """Whether a row that merely ran the role is no proof of it.

    Args:
        role: a role name.
        root: the tree whose metadata decides, the default branch in CI, so a
            branch under test cannot turn its own role into a helper.
        new_categories: whether the pull request changes the category file, so
            the one in *root* cannot judge a role that *root* does not hold.

    Returns:
        False for a role CI cannot deploy as a row of its own: no category of
        ``meta/categories.yml`` marks it invokable, or its metadata leaves no
        deploy mode to test.
    """
    roles = root / "roles"
    folder = roles / role
    if new_categories and not folder.is_dir():
        return True
    if not role_is_invokable(role, roles):
        return False
    offered = role_deploy_modes(folder, role_name=role)
    skipped = get_role_test_skips(folder, role_name=role)
    return any(enabled and mode not in skipped for mode, enabled in offered.items())
