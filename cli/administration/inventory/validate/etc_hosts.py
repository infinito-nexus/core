from __future__ import annotations

from typing import Any

from utils.domains.etc_hosts import entry_errors, entry_errors_at

ROLE = "sys-hostname"
JINJA_OPEN = "{{"


def _templated(value: Any) -> bool:
    if isinstance(value, str):
        return JINJA_OPEN in value
    if isinstance(value, dict):
        return any(_templated(item) for item in value.values())
    if isinstance(value, list):
        return any(_templated(item) for item in value)
    return False


def _entries(applications: dict) -> Any:
    node: Any = applications
    for key in (ROLE, "services", "hosts"):
        node = node.get(key) if isinstance(node, dict) else None
    return node.get("entries", []) if isinstance(node, dict) else []


def _errors(entries: Any) -> list[str]:
    if not isinstance(entries, list):
        return [] if _templated(entries) else entry_errors(entries)
    return [
        error
        for index, entry in enumerate(entries)
        if not _templated(entry)
        for error in entry_errors_at(index, entry)
    ]


def validate_etc_hosts_entries(inventory_applications: dict[str, dict]) -> list[str]:
    """Args:
        inventory_applications: inventory file path mapped to its
            ``applications`` block, see ``load_inventory_files()``.

    Returns:
        One message per defect, naming the file and the entry; entries
        holding Jinja yield none.
    """
    return [
        f"{source}: {ROLE}.services.hosts.{error}"
        for source, applications in inventory_applications.items()
        if isinstance(applications, dict)
        for error in _errors(_entries(applications))
    ]
