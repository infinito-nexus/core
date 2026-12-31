"""The texts a role has for the messages about its findings."""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml
from utils.i18n.keyed import keyed_catalogue
from utils.i18n.languages import SOURCE_LANGUAGE
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import Entry, entries_of

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

DOMAIN = "wazuh"
TOLD = ("critical", "high")
OTHER = "other"
WHAT, NEXT = "what", "next"
WORDS = ("app", "host", "since", "count", "source", NEXT, "link")


def source_of(role: str, roles_dir: Path) -> dict[str, str]:
    """
    Args:
        role: a role.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        The English texts of ``locale/wazuh.yml`` of the role by their key,
        nothing for a role without one.
    """
    path = roles_dir / role / "locale" / f"{DOMAIN}.yml"
    return load_yaml(str(path)) if path.is_file() else {}


def catalogue_of(role: str, roles_dir: Path) -> dict[str, dict[str, str]]:
    """
    Args:
        role: a role.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        Per language what :func:`source_of` returns.
    """
    source = source_of(role, roles_dir)
    if not source:
        return {}
    return keyed_catalogue(
        roles_dir.parent,
        lambda key: f"{DOMAIN}:{key}",
        source,
        roles_dir / role,
        DOMAIN,
    )


class Texts:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.
    """

    def __init__(self, roles_dir: Path) -> None:
        self.roles_dir = roles_dir
        self.held: dict[str, dict[str, dict[str, str]]] = {}

    def of(self, role: str, language: str) -> dict[str, str]:
        """
        Returns:
            The texts of a role. A language it does not have gives the English
            ones.
        """
        if role not in self.held:
            self.held[role] = catalogue_of(role, self.roles_dir)
        held = self.held[role]
        return held.get(language, held.get(SOURCE_LANGUAGE, {}))

    def about(self, entry: Entry, language: str) -> dict[str, str]:
        """
        Args:
            entry: a rule or a monitor.
            language: an ISO 639-1 code.

        Returns:
            ``severity``, ``what`` happened and what to do ``next``. A role
            without texts for its entry gives the ones for any finding.
        """
        own, shared = self.of(entry.role, language), self.of(WATCHER, language)
        key = entry.name if f"{entry.name}.{WHAT}" in own else OTHER
        texts = own if key == entry.name else shared
        return {
            "severity": shared[f"severity.{entry.level}"],
            WHAT: texts[f"{key}.{WHAT}"],
            NEXT: texts[f"{key}.{NEXT}"],
        }

    def words(self, language: str) -> dict[str, str]:
        shared = self.of(WATCHER, language)
        return {word: shared[f"word.{word}"] for word in WORDS}


def told(roles: Iterable[str], roles_dir: Path) -> list[Entry]:
    """
    Args:
        roles: the roles whose content the manager holds.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        Their rules and monitors urgent enough for a message.
    """
    chosen = set(roles)
    return [
        entry
        for entry in entries_of(roles_dir)
        if entry.role in chosen and entry.level in TOLD
    ]


def text_errors(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        One line per rule or monitor that sends a message and has no text for
        it, and one per text nothing uses.
    """
    entries = entries_of(roles_dir)
    needed: dict[str, set[str]] = {
        WATCHER: {
            *(f"severity.{level}" for level in TOLD),
            *(f"word.{word}" for word in WORDS),
            *(f"{OTHER}.{part}" for part in (WHAT, NEXT)),
        }
    }
    for entry in told({entry.role for entry in entries}, roles_dir):
        needed.setdefault(entry.role, set()).update(
            f"{entry.name}.{part}" for part in (WHAT, NEXT)
        )
    errors = []
    for role in sorted({*needed, *(entry.role for entry in entries)}):
        held = {key for key, text in source_of(role, roles_dir).items() if text}
        wanted = needed.get(role, set())
        page = f"roles/{role}/locale/{DOMAIN}.yml"
        errors += [f"{page} lacks {key}" for key in sorted(wanted - held)]
        errors += [f"{page}: nothing uses {key}" for key in sorted(held - wanted)]
    return errors
