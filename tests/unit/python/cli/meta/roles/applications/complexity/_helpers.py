"""Builders of the role trees the complexity tests run against."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cli.meta.roles.applications.complexity.reach import Rounds
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_VARS_MAIN,
)

if TYPE_CHECKING:
    from pathlib import Path

    from cli.meta.roles.applications.complexity.model import ComplexityRow


def _mk_role(
    roles_dir: Path,
    role: str,
    services_yaml: str,
) -> None:
    role_dir = roles_dir / role
    vars_file = role_dir / ROLE_FILE_VARS_MAIN
    services_file = role_dir / ROLE_FILE_META_SERVICES
    vars_file.parent.mkdir(parents=True, exist_ok=True)
    services_file.parent.mkdir(parents=True, exist_ok=True)
    vars_file.write_text(f"application_id: {role}\n", encoding="utf-8")
    services_file.write_text(services_yaml, encoding="utf-8")


def _mk_variants(roles_dir: Path, role: str, variants_yaml: str) -> None:
    path = roles_dir / role / ROLE_FILE_META_VARIANTS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(variants_yaml, encoding="utf-8")


CLEARNET_ONLY = frozenset({"clearnet"})
CLEARNET_AND_TOR = frozenset({"clearnet", "tor"})
COMPOSE_ONLY = frozenset({"compose"})
COMPOSE_AND_HOST = frozenset({"compose", "host"})


def _planner(
    runs: dict[tuple[str, int], dict[str, int]] | None = None,
    *,
    networks: dict[tuple[str, int], frozenset[str]] | None = None,
    modes: dict[tuple[str, int], frozenset[str]] | None = None,
) -> Rounds:
    """A ``planner`` stub answering from fixed tables.

    Args:
        runs: ``{(role, variant): {role: variant}}`` per coverer; a row absent
            from it runs every role of its ``services`` in variant 0.
        networks: ``{(role, variant): network modes}``; a row absent from it
            takes clearnet only.
        modes: ``{(role, variant): deploy modes}``; a row absent from it is
            tested in compose only.

    Returns:
        :class:`Rounds` answering from those tables.
    """

    def key(row: ComplexityRow) -> tuple[str, int]:
        return (row.name, row.variant or 0)

    return Rounds(
        lambda row: (modes or {}).get(key(row), COMPOSE_ONLY),
        lambda row: (networks or {}).get(key(row), CLEARNET_ONLY),
        lambda row: (runs or {}).get(
            key(row), {**dict.fromkeys(row.services, 0), row.name: row.variant or 0}
        ),
    )
