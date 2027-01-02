from __future__ import annotations

from typing import TYPE_CHECKING

from cli.build.docs import markers
from utils.roles.applications.wazuh.monitoring import RoleMonitoring, read_roles
from utils.roles.custom import is_pulled

if TYPE_CHECKING:
    from pathlib import Path

    from utils.roles.applications.wazuh.monitoring import Contract

DOC = "docs/security/monitoring.md"
BEGIN = "<!-- monitoring-table:begin -->"
END = "<!-- monitoring-table:end -->"
OPEN = "open"


def _log(contract: Contract) -> str:
    if not contract.logs:
        return f"`{contract.log}`"
    return ", ".join(f"`{log}` ({flavor})" for flavor, log in contract.logs.items())


def _row(role: RoleMonitoring) -> str:
    contract = role.contract
    cells = (
        f"`{role.role}`",
        f"`{contract.tier}`" if contract else OPEN,
        _log(contract) if contract else OPEN,
        ", ".join(role.probes) or "none",
    )
    return f"| {' | '.join(cells)} |"


def _in_tree(role_dir: Path) -> bool:
    return not role_dir.is_symlink() and not is_pulled(role_dir.parent, role_dir.name)


def render(roles_dir: Path) -> str:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        The Markdown table of its roles. Pulled and linked roles are left out,
        because the committed table must not depend on what a checkout adds.

    Raises:
        ValueError: the metadata or the contract of a role cannot be read.
    """
    roles = [role for role in read_roles(roles_dir) if _in_tree(roles_dir / role.role)]
    faults = [line for role in roles for line in role.named(role.faults)]
    if faults:
        raise ValueError("\n".join(faults))
    return "\n".join(
        [
            "| Role | Target tier | Log | Probes that apply |",
            "|---|---|---|---|",
            *map(_row, roles),
        ]
    )


def update(text: str, roles_dir: Path) -> str:
    """
    Args:
        text: the page that holds the table.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        *text* with the table of *roles_dir*.

    Raises:
        ValueError: a contract cannot be read, or the page lacks its markers.
    """
    return markers.replace_block(text, render(roles_dir), begin=BEGIN, end=END, doc=DOC)
