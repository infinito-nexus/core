from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.legal.facts import ai_services, days_of, direct_way
from utils.legal.schema import validate
from utils.roles.mapping import (
    ROLE_FILE_META_DOMAINS,
    ROLE_FILE_META_LEGAL,
    ROLE_FILE_META_SERVER,
    ROLE_FILE_META_SERVICES,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

INJECTED_SCRIPT = "templates/javascript.js.j2"
SCRIPT_SOURCES = ("service_provider.legal", "legal_entry_links")
LINK = re.compile(r"https?://[^\s\"',;)]+")
MOVING_NAMES = frozenset(
    {"HEAD", "current", "dev", "develop", "latest", "main", "master", "stable"}
)


def has_web_face(role_dir: Path) -> bool:
    """
    Args:
        role_dir: ``roles/<role>``.

    Returns:
        Whether the role serves a site of its own.
    """
    return (role_dir / ROLE_FILE_META_SERVER).is_file() or (
        role_dir / ROLE_FILE_META_DOMAINS
    ).is_file()


def declaration_problems(role_dir: Path, vocabulary: dict[str, Any]) -> list[str]:
    """
    Args:
        role_dir: ``roles/<role>``.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        ``<role>: <problem>`` lines; empty when ``meta/legal.yml`` exists and is valid.
    """
    path = role_dir / ROLE_FILE_META_LEGAL
    if not path.is_file():
        return [f"{role_dir.name}: no {ROLE_FILE_META_LEGAL}"]
    declaration = load_yaml_any(str(path), default_if_missing=None)
    problems = validate(declaration, vocabulary, has_web_face(role_dir))
    if not problems:
        problems = _unknown_service(role_dir, declaration["ai"])
        problems += _unknown_days(role_dir, declaration)
        problems += _missing_script(role_dir, declaration)
        problems += _moving_links(role_dir, declaration)
    return [f"{role_dir.name}: {problem}" for problem in problems]


def _unknown_service(role_dir: Path, facts: dict[str, Any]) -> list[str]:
    services = load_yaml_any(
        str(role_dir / ROLE_FILE_META_SERVICES), default_if_missing={}
    )
    return [
        f"ai.service: `{service}` is not in {ROLE_FILE_META_SERVICES}"
        for service in ai_services(facts)
        if service not in services
    ] + _unknown_way(services, facts)


def _unknown_way(services: dict[str, Any], facts: dict[str, Any]) -> list[str]:
    if "direct" not in facts:
        return []
    try:
        way = direct_way(services, facts["direct"])
    except (KeyError, TypeError):
        way = None
    if isinstance(way, dict) and {"enabled", "url"} <= way.keys():
        return []
    return [
        (
            f"ai.direct: `{facts['direct']}` is no mapping with `enabled` and `url` in "
            f"{ROLE_FILE_META_SERVICES}"
        )
    ]


def _unknown_days(role_dir: Path, declaration: dict[str, Any]) -> list[str]:
    services = load_yaml_any(
        str(role_dir / ROLE_FILE_META_SERVICES), default_if_missing={}
    )
    problems = []
    for index, entry in enumerate(declaration["processing"]):
        if isinstance(entry["retention"], dict):
            try:
                days_of(services, entry["retention"]["days"])
            except ValueError as error:
                problems.append(f"processing[{index}].retention: {error}")
    return problems


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def _names_of(link: str) -> list[str]:
    parts = urlsplit(link)
    path = [segment for segment in parts.path.split("/") if segment]
    if parts.hostname == "raw.githubusercontent.com":
        ref = path[2:]
        return ref[2:3] if ref[:1] == ["refs"] else ref[:1]
    for marker in ("blob", "tree"):
        if marker in path[2:]:
            return path[path.index(marker, 2) + 1 :][:1]
    if parts.hostname == "github.com" and len(path) == 2:
        return ["HEAD"]
    return path


def _moving_links(role_dir: Path, declaration: dict[str, Any]) -> list[str]:
    services = load_yaml_any(
        str(role_dir / ROLE_FILE_META_SERVICES), default_if_missing={}
    )
    deployed = {
        str(service[key])
        for service in services.values()
        if isinstance(service, dict)
        for key in ("ref", "version")
        if key in service
    }
    links = {link for text in _strings(declaration) for link in LINK.findall(text)}
    return [
        f"{link} follows a moving name; link the version the role runs"
        for link in sorted(links)
        if (MOVING_NAMES - deployed).intersection(_names_of(link))
    ]


def _missing_script(role_dir: Path, declaration: dict[str, Any]) -> list[str]:
    native = declaration.get("native_entry") or {}
    if native.get("route") != "script":
        return []
    script = role_dir / INJECTED_SCRIPT
    text = read_text(str(script)) if script.is_file() else ""
    if any(source in text for source in SCRIPT_SOURCES):
        return []
    return [
        (
            f"native_entry.route: `script` needs {INJECTED_SCRIPT} to write the entry "
            f"from {' or '.join(f'`{source}`' for source in SCRIPT_SOURCES)}"
        )
    ]
