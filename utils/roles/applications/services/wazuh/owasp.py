"""Map every OWASP Top 10:2025 category to the Wazuh rules that detect it.

``roles/web-app-wazuh/files/wazuh/owasp.yml`` is the mapping: each category
lists its rule IDs, or names why it has no log signal. Every listed rule
carries the group ``owasp_2025_<category>`` and has a logtest sample, so the
dashboard filters by category and the deploy proves each mapped rule fires.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.wazuh import (
    DEPLOYED_CODE_RULE_IDS,
    GIT_SETTINGS_RULE_IDS,
    MANAGER_ROLE,
    SAMPLES_FILE,
    wazuh_dir,
)
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from pathlib import Path

CATEGORIES = tuple(f"A{number:02d}" for number in range(1, 11))
MAPPING_FILE = "owasp.yml"
BASE_RULES = ("templates", "ruleset", "base", "rules.xml.j2")
_RULE = re.compile(r'<rule id="([^"]+)"[^>]*>(.*?)</rule>', re.DOTALL)
_TEMPLATED_ID = re.compile(r"^\{\{\s*(\w+)\s*\}\}$")
_CONSTANT = re.compile(
    r"^\{\{\s*WAZUH_(GIT_SETTINGS|DEPLOYED_CODE)_RULE_IDS\.(\w+)\s*\}\}$"
)


def group(category: str) -> str:
    """Return the Wazuh group of an OWASP category, e.g. ``owasp_2025_a07``.

    Args:
        category: ``A01`` to ``A10``.
    """
    return f"owasp_2025_{category.lower()}"


def _base_ids(roles_dir: Path) -> dict[str, int]:
    """Return every rule-ID variable of the manager's vars resolved to its number."""
    constants = {
        "GIT_SETTINGS": GIT_SETTINGS_RULE_IDS,
        "DEPLOYED_CODE": DEPLOYED_CODE_RULE_IDS,
    }
    resolved: dict[str, int] = {}
    variables = (
        load_yaml_any(
            str(roles_dir / MANAGER_ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={}
        )
        or {}
    )
    for name, value in variables.items():
        if isinstance(value, int) and not isinstance(value, bool):
            resolved[name] = value
        elif isinstance(value, str) and (match := _CONSTANT.match(value)):
            resolved[name] = constants[match.group(1)][match.group(2)]
    return resolved


def rule_groups(roles_dir: Path) -> dict[int, str]:
    """Return the body of every rule with a fixed ID, keyed by that ID.

    Args:
        roles_dir: the directory holding every role.

    Returns:
        The rule bodies of every role's ``files/wazuh/rules.xml`` and of the
        manager's base rules, whose templated IDs resolve through its vars.
    """
    bodies: dict[int, str] = {}
    base_ids = _base_ids(roles_dir)
    sources = [
        path / "files" / "wazuh" / "rules.xml" for path in sorted(roles_dir.iterdir())
    ]
    sources.append(roles_dir.joinpath(MANAGER_ROLE, *BASE_RULES))
    for source in sources:
        if not source.is_file():
            continue
        for raw_id, body in _RULE.findall(read_text(str(source))):
            if raw_id.isdigit():
                bodies[int(raw_id)] = body
            elif (match := _TEMPLATED_ID.match(raw_id)) and match.group(1) in base_ids:
                bodies[base_ids[match.group(1)]] = body
    return bodies


def sampled_rules(roles_dir: Path) -> set[int]:
    """Return every rule ID some role's ``samples.yml`` proves.

    Args:
        roles_dir: the directory holding every role.
    """
    rules: set[int] = set()
    for path in sorted(roles_dir.iterdir()):
        samples = (
            load_yaml_any(
                str(wazuh_dir(roles_dir, path.name) / SAMPLES_FILE),
                default_if_missing=[],
            )
            or []
        )
        rules.update(
            int(s["rule"]) for s in samples if isinstance(s, dict) and "rule" in s
        )
    return rules


def owasp_errors(roles_dir: Path) -> list[str]:
    """Check the OWASP mapping against the rules and samples.

    Args:
        roles_dir: the directory holding every role.

    Returns:
        One message per category that is missing, maps no rule without a
        ``reason``, or lists a rule that does not exist, lacks its
        ``owasp_2025_<category>`` group or has no sample; and per rule that
        carries an OWASP group its category does not list.
    """
    mapping: dict[str, Any] = (
        load_yaml_any(
            str(wazuh_dir(roles_dir, MANAGER_ROLE) / MAPPING_FILE),
            default_if_missing={},
        )
        or {}
    )
    bodies = rule_groups(roles_dir)
    sampled = sampled_rules(roles_dir)
    errors: list[str] = []
    listed: dict[int, str] = {}
    for category in CATEGORIES:
        entry = mapping.get(category)
        if not isinstance(entry, dict):
            errors.append(f"{category}: missing from {MAPPING_FILE}")
            continue
        rules = entry.get("rules") or []
        if not rules and not str(entry.get("reason") or "").strip():
            errors.append(f"{category}: maps no rule, so it needs a reason")
        for rule in rules:
            listed[int(rule)] = category
            if int(rule) not in bodies:
                errors.append(f"{category}: rule {rule} does not exist")
                continue
            if group(category) not in bodies[int(rule)]:
                errors.append(
                    f"{category}: rule {rule} lacks the group {group(category)}"
                )
            if int(rule) not in sampled:
                errors.append(f"{category}: rule {rule} has no logtest sample")
    errors.extend(
        f"rule {rule} carries {group(category)}, but {MAPPING_FILE} does not list it there"
        for rule, body in sorted(bodies.items())
        for category in CATEGORIES
        if group(category) in body and listed.get(rule) != category
    )
    return errors
