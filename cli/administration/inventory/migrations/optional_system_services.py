from __future__ import annotations

from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap

from cli.administration.inventory.ruamel_io import (
    dump_document,
    ensure_map,
    load_document,
)
from utils.roles import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

ID = "optional-system-services"
SINCE = "17.1.0"
CATEGORY = "svc-ctl"


def roles() -> list[str]:
    """Returns:
        Every role of the CATEGORY category, by name.
    """
    return sorted(p.name for p in (PROJECT_ROOT / "roles").glob(f"{CATEGORY}-*") if p.is_dir())


def apply(inventory_file: Path, host: str) -> bool:
    """Args:
        inventory_file: the inventory to extend.
        host: the host that joins the group of every role of ``roles()``.

    Returns:
        Whether the inventory changed; a host already in a group keeps its vars.
    """
    document = load_document(inventory_file)
    children = ensure_map(ensure_map(document, "all"), "children")
    changed = False
    for role in roles():
        hosts = ensure_map(ensure_map(children, role), "hosts")
        if host not in hosts:
            hosts[host] = CommentedMap()
            changed = True
    if changed:
        dump_document(inventory_file, document)
    return changed
