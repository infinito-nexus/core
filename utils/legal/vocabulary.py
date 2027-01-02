from __future__ import annotations

from pathlib import Path
from typing import Any

from utils.cache.yaml import load_yaml

LEGAL_ROLE = "web-svc-legal"
MEASURING_ROLE = "web-app-matomo"
VOCABULARY_FILE = Path("roles") / LEGAL_ROLE / "files" / "vocabulary.yml"
LIST_TERMS = (
    "purposes",
    "data",
    "bases",
    "retention",
    "storage_kinds",
    "parties",
    "ai_models",
    "routes",
    "statistics_levels",
    "safeguards",
    "eea",
)


def load_vocabulary(root: Path) -> dict[str, Any]:
    """
    Args:
        root: repository root holding ``roles/web-svc-legal``.

    Returns:
        Every list of :data:`LIST_TERMS` as a frozenset and
        ``cookie_categories`` mapping each category to whether it needs consent.

    Raises:
        KeyError: the file lacks one of the vocabularies, naming it.
    """
    raw = load_yaml(root / VOCABULARY_FILE)
    vocabulary: dict[str, Any] = {name: frozenset(raw[name]) for name in LIST_TERMS}
    vocabulary["cookie_categories"] = {
        name: bool(spec["consent"]) for name, spec in raw["cookie_categories"].items()
    }
    return vocabulary


def consent_categories(vocabulary: dict[str, Any]) -> frozenset[str]:
    """
    Args:
        vocabulary: the mapping :func:`load_vocabulary` returns.

    Returns:
        The cookie categories a visitor must allow before they are set.
    """
    return frozenset(
        name for name, needs in vocabulary["cookie_categories"].items() if needs
    )
