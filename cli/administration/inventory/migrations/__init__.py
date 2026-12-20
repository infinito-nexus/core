from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from cli.administration.inventory.ruamel_io import dump_document, load_document

from . import optional_system_services

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = ["MIGRATIONS", "MIGRATIONS_RECORD", "Migration", "ordered", "run_migrations"]

MIGRATIONS_RECORD = "_INFINITO_MIGRATIONS"


@dataclass(frozen=True)
class Migration:
    id: str
    since: str
    apply: Callable[[Path, str], bool]


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        id=optional_system_services.ID,
        since=optional_system_services.SINCE,
        apply=optional_system_services.apply,
    ),
)


def _semver(version: str) -> tuple[int, int, int]:
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def ordered(migrations: tuple[Migration, ...]) -> list[Migration]:
    """Args:
        migrations: the registry to order.

    Returns:
        The migrations by release, ties kept in registry order.

    Raises:
        SystemExit: two migrations share an id.
    """
    ids = [migration.id for migration in migrations]
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    if duplicates:
        raise SystemExit(
            f"duplicate inventory migration id(s): {', '.join(duplicates)}"
        )
    return sorted(migrations, key=lambda migration: _semver(migration.since))


def run_migrations(
    inventory_file: Path,
    host_vars_file: Path,
    host: str,
    migrations: tuple[Migration, ...],
) -> list[str]:
    """Args:
        inventory_file: the inventory whose groups the migrations may change.
        host_vars_file: the host's vars file holding the migrations record.
        host: the host the migrations apply to.
        migrations: the registry to run.

    Returns:
        The ids of the migrations that ran now; a recorded id never runs again.
    """
    document = load_document(host_vars_file)
    record = dict(document.get(MIGRATIONS_RECORD) or {})
    ran = []
    for migration in ordered(migrations):
        if migration.id in record:
            continue
        migration.apply(inventory_file, host)
        record[migration.id] = migration.since
        ran.append(migration.id)
    if ran:
        document[MIGRATIONS_RECORD] = record
        dump_document(host_vars_file, document)
    return ran
