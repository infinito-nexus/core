from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from typing import Any

SELF_RESOLVE_ADDRESS = "127.0.0.1"
ENTRY_KEYS = frozenset({"ip", "names"})


def _is_host_name(name: Any) -> bool:
    return (
        isinstance(name, str)
        and bool(name)
        and not any(char.isspace() or char == "#" for char in name)
    )


def _is_ip(value: Any) -> bool:
    try:
        ipaddress.ip_address(value if isinstance(value, str) else "")
    except ValueError:
        return False
    return True


def entry_errors_at(index: int, entry: Any) -> list[str]:
    """Args:
        index: the position of the entry in ``entries``.
        entry: a mapping with an ``ip`` string and a non-empty ``names``
            list of host names.

    Returns:
        Messages naming the entry index and the defect, empty when valid.
    """
    where = f"entries[{index}]"
    if not isinstance(entry, Mapping):
        return [f"{where} must be a mapping with ip and names"]
    errors: list[str] = []
    unknown = sorted(str(key) for key in entry if key not in ENTRY_KEYS)
    if unknown:
        errors.append(f"{where} has unknown keys {', '.join(unknown)}")
    if not _is_ip(entry.get("ip")):
        errors.append(f"{where}.ip {entry.get('ip')!r} is no IP address")
    names = entry.get("names")
    if not isinstance(names, list) or not names:
        errors.append(f"{where}.names must be a non-empty list of host names")
        return errors
    errors.extend(
        f"{where}.names[{position}] {name!r} is no host name"
        for position, name in enumerate(names)
        if not _is_host_name(name)
    )
    return errors


def entry_errors(entries: Any) -> list[str]:
    """Args:
        entries: the ``services.hosts.entries`` value of ``sys-hostname``,
            a list of entries as :func:`entry_errors_at` expects them.

    Returns:
        Messages naming the entry index and the defect, empty when every
        entry is valid.
    """
    if not isinstance(entries, list):
        return [f"entries must be a list, got {type(entries).__name__}"]
    return [
        error
        for index, entry in enumerate(entries)
        for error in entry_errors_at(index, entry)
    ]


def block_lines(entries: list, self_resolve_names: Iterable[str]) -> list[str]:
    """Args:
        entries: manual entries that :func:`entry_errors` accepts.
        self_resolve_names: the names to map to ``SELF_RESOLVE_ADDRESS``.

    Returns:
        One ``<ip> <name>...`` line per manual entry in their order, then one
        ``127.0.0.1 <name>`` line per sorted self-resolve name that no manual
        entry lists, so a manual address wins over self-resolution.
    """
    lines = [" ".join([entry["ip"], *entry["names"]]) for entry in entries]
    covered = {name.lower() for entry in entries for name in entry["names"]}
    lines.extend(
        f"{SELF_RESOLVE_ADDRESS} {name}"
        for name in sorted(set(self_resolve_names))
        if name.lower() not in covered
    )
    return lines
