from __future__ import annotations

import os

from utils.symbol_glossary import to_emoji

MIGRATION_MODES = ("auto", "enabled", "disabled")

MIGRATION_WORDS = {"on": True, "off": False}

MIGRATION_GLYPH_WORDS = {"upgrade": True, "fresh": False}


def migration_glyph(migrated: bool) -> str:
    return to_emoji("upgrade" if migrated else "fresh")


def resolve_migration_mode(raw: str | None = None) -> str:
    """Args:
        raw: explicit value; ``None`` reads ``INFINITO_MIGRATION``.

    Returns:
        one of :data:`MIGRATION_MODES`, ``auto`` for an unknown or empty value.
    """
    if raw is None:
        raw = os.environ.get("INFINITO_MIGRATION")
    value = (raw or "").strip().lower()
    return value if value in MIGRATION_MODES else "auto"


def migration_states(baseline: str, *, migration_mode: str = "auto") -> list[bool]:
    """Args:
    baseline: the role's baseline tag, empty when it has none.
    migration_mode: the run's axis mode.
    """
    if not baseline or migration_mode == "disabled":
        return [False]
    if migration_mode == "enabled":
        return [True]
    return [False, True]


def pinned_migration_states(
    baseline: str, *, pin: bool | None = None, migration_mode: str = "auto"
) -> list[bool]:
    """Args:
    baseline: the role's baseline tag, empty when it has none.
    pin: the state the row asked for, or None for every state.
    migration_mode: the run's axis mode.
    """
    states = migration_states(baseline, migration_mode=migration_mode)
    if migration_mode in ("enabled", "disabled") or pin is None:
        return states
    return [state for state in states if state == pin]


def wants_migration(position: int, sweep: int) -> bool:
    return (position // 4 + sweep // 8) % 2 == 1


def rotated_migration(
    baseline: str,
    *,
    position: int,
    sweep: int,
    pin: bool | None = None,
    migration_mode: str = "auto",
) -> bool:
    """Args:
    baseline: the role's baseline tag, empty when it has none.
    position: the row's index in the global discovery order.
    sweep: sweep number.
    pin: the state a selection token pinned, or None.
    migration_mode: the run's axis mode.
    """
    if not baseline or migration_mode == "disabled":
        return False
    if migration_mode == "enabled":
        return True
    if pin is not None:
        return pin
    return wants_migration(position, sweep)
