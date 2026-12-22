from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import ip_network
from typing import Any

from utils.access.sources import ANY, BUILTIN_SOURCES, EVERY_ADDRESS, TOR, normalised

SOURCE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
CLASS_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
YAML_BOOL_WORDS = frozenset({"yes", "no", "on", "off", "true", "false"})
PUBLIC = "public"
INTERNAL = "internal"
ADMINISTRATOR = "administrator"
DEFAULT_CLASSES = (PUBLIC, INTERNAL, ADMINISTRATOR)
ADMITTED = 1
REFUSED = 0


class AccessError(ValueError):
    pass


@dataclass(frozen=True)
class Geo:
    """
    Args:
        default: the ``geo`` value of every address no entry covers.
        allowed: the CIDRs ``geo`` admits.
        onion: whether a request through the onion listener is admitted.
    """

    default: int
    allowed: tuple[str, ...]
    onion: bool

    @property
    def admits_any(self) -> bool:
        return self.default == ADMITTED

    def admitted(self) -> list[str]:
        if self.admits_any:
            return list(EVERY_ADDRESS)
        return list(self.allowed)


def check_name(key: str, name: Any, pattern: re.Pattern[str], kind: str) -> None:
    """
    Args:
        key: the dotted inventory key, for the message.
        name: the source or class name.
        pattern: the pattern the name must match.
        kind: ``source`` or ``class``.

    Raises:
        AccessError: when the name misses the pattern or is a YAML 1.1 bool
            word.
    """
    bool_word = isinstance(name, bool) or (
        isinstance(name, str) and name in YAML_BOOL_WORDS
    )
    if not bool_word and (not isinstance(name, str) or not pattern.match(name)):
        raise AccessError(f"{key}: a {kind} name must match {pattern.pattern}")
    if bool_word:
        raise AccessError(
            f"{key}: a {kind} name may be no YAML 1.1 bool word "
            f"({', '.join(sorted(YAML_BOOL_WORDS))}), which Ansible reads as a "
            "boolean when unquoted"
        )


def operator_sources(raw: Any) -> dict[str, list[str]]:
    """
    Args:
        raw: the inventory mapping of a source name to one CIDR or a list.

    Returns:
        The validated ``ACCESS_SOURCES``.
    """
    if raw in (None, ""):
        return {}
    if not isinstance(raw, Mapping):
        raise AccessError("ACCESS_SOURCES must map a source name to CIDRs")
    return {name: source_cidrs(name, value) for name, value in raw.items()}


def source_cidrs(name: Any, value: Any) -> list[str]:
    """
    Args:
        name: an operator source name.
        value: its CIDR or list of CIDRs.

    Returns:
        The validated CIDRs of the source.
    """
    key = f"ACCESS_SOURCES.{name}"
    check_name(key, name, SOURCE_NAME, "source")
    if name in BUILTIN_SOURCES:
        raise AccessError(f"{key}: '{name}' is a built-in source")
    cidrs = [value] if isinstance(value, str) else value
    if not isinstance(cidrs, (list, tuple)) or not cidrs:
        raise AccessError(f"{key}: expected a CIDR or a non-empty list of CIDRs")
    try:
        return normalised(cidrs)
    except ValueError as exc:
        raise AccessError(f"{key}: {exc}") from exc


def validate_classes(raw: Any, sources: Mapping[str, Any]) -> dict[str, list[str]]:
    """
    Args:
        raw: the mapping of a class name to a list of source names.
        sources: every known source, built-in and operator-defined.

    Returns:
        The validated ``ACCESS_CLASSES``.
    """
    if not isinstance(raw, Mapping):
        raise AccessError("ACCESS_CLASSES must map a class name to source names")
    missing = [name for name in DEFAULT_CLASSES if name not in raw]
    if missing:
        raise AccessError(
            "ACCESS_CLASSES: the classes "
            + ", ".join(f"ACCESS_CLASSES.{name}" for name in missing)
            + " are missing"
        )
    return {
        name: class_members(name, members, sources) for name, members in raw.items()
    }


def class_members(name: Any, members: Any, sources: Mapping[str, Any]) -> list[str]:
    """
    Args:
        name: a class name.
        members: its source names.
        sources: every known source, built-in and operator-defined.

    Returns:
        The validated source names of the class, each once.
    """
    key = f"ACCESS_CLASSES.{name}"
    check_name(key, name, CLASS_NAME, "class")
    if not isinstance(members, (list, tuple)) or not members:
        raise AccessError(f"{key}: expected a non-empty list of source names")
    for member in members:
        if isinstance(member, bool):
            check_name(key, member, SOURCE_NAME, "source")
    unknown = [str(member) for member in members if member not in sources]
    if unknown:
        raise AccessError(f"{key}: unknown source(s) {', '.join(unknown)}")
    return list(dict.fromkeys(str(member) for member in members))


def geo(members: list[str], sources: Mapping[str, list[str]]) -> Geo:
    """
    Args:
        members: the source names of the class.
        sources: every known source mapped to its CIDRs.
    """
    if ANY in members:
        return Geo(ADMITTED, (), True)
    admitted = normalised(cidr for member in members for cidr in sources[member])
    return Geo(REFUSED, tuple(admitted), TOR in members)


def resolve(
    classes: Mapping[str, list[str]], sources: Mapping[str, list[str]]
) -> dict[str, Geo]:
    """
    Args:
        classes: the validated classes.
        sources: every known source mapped to its CIDRs.
    """
    return {name: geo(members, sources) for name, members in classes.items()}


def admits(classification: Geo, source: str, sources: Mapping[str, list[str]]) -> bool:
    """
    Args:
        classification: the class as the edge compiles it.
        source: a source name; ``tor`` stands for the onion listener.
        sources: every known source mapped to its CIDRs.
    """
    if classification.admits_any:
        return True
    if source == TOR:
        return classification.onion
    allowed = [ip_network(cidr) for cidr in classification.allowed]
    networks = [ip_network(cidr) for cidr in sources[source]]
    return bool(networks) and all(
        any(
            network.version == entry.version and network.subnet_of(entry)
            for entry in allowed
        )
        for network in networks
    )
