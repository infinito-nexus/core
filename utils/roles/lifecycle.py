"""Role lifecycle facts, read from ``meta/lifecycles.yml`` (the SPOT), and the
CI-tested envelope, read from ``default.env``."""

from __future__ import annotations

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.env.parser import parse_static_env

LIFECYCLES: dict[str, dict] = load_yaml(PROJECT_ROOT / "meta" / "lifecycles.yml")

STAGES: tuple[str, ...] = tuple(LIFECYCLES)

UNMAINTAINED: frozenset[str] = frozenset(
    stage for stage, entry in LIFECYCLES.items() if not entry["updates"]
)


def tested_lifecycles() -> frozenset[str]:
    """Lifecycle stages the CI test-deploy discovery exercises.

    Reads the ``INFINITO_LIFECYCLES`` value from ``default.env`` so the
    envelope has a single source of truth instead of being duplicated as a
    hardcoded set at every consumer.
    """
    raw = parse_static_env(PROJECT_ROOT / "default.env")["INFINITO_LIFECYCLES"]
    return frozenset(raw.split())


def services_lifecycle(services: dict) -> str:
    """The role's lifecycle stage, empty when no service names one.

    Args:
        services: the parsed ``meta/services.yml`` of one role.

    Returns:
        The stage of the one entry that carries a ``lifecycle`` field, which
        is the role's primary service.
    """
    for entry in services.values():
        if isinstance(entry, dict) and entry.get("lifecycle"):
            return str(entry["lifecycle"])
    return ""
