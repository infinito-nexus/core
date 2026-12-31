from __future__ import annotations

from pathlib import Path

from ansible.errors import AnsibleFilterError

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_TESTS

CLI_TEST_KIND, LATE = "cli", "late"


def cli_roles_of_pass(
    roles: list[str], playbook_dir: str, late: bool, undeclared: bool
) -> list[str]:
    """
    Args:
        roles: the roles whose CLI test the deploy runs.
        playbook_dir: repository root holding ``roles/``.
        late: whether the late pass runs. It takes the roles that set
            ``cli.late`` in their ``meta/tests.yml``, the first pass the others.
        undeclared: what ``cli.late`` is for a role that does not set it.

    Returns:
        The roles whose test runs in this pass, in the given order.
    """
    base = Path(playbook_dir) / "roles"
    return [role for role in roles if _is_late(base / role, undeclared) == late]


def _is_late(role_dir: Path, undeclared: bool) -> bool:
    tests = load_yaml_any(str(role_dir / ROLE_FILE_META_TESTS), default_if_missing={})
    declared = tests.get(CLI_TEST_KIND) or {}
    if LATE not in declared:
        return undeclared
    if not isinstance(declared[LATE], bool):
        raise AnsibleFilterError(
            f"{role_dir.name}: {CLI_TEST_KIND}.{LATE} in {ROLE_FILE_META_TESTS} "
            f"must be true or false, got {declared[LATE]!r}"
        )
    return declared[LATE]


class FilterModule:
    def filters(self):
        return {"cli_roles_of_pass": cli_roles_of_pass}
