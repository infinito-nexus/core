"""The host_vars leaves that belong to one mesh member alone: the transport
:mod:`.transport` points at its mesh address and the identity :mod:`.write`
gives it on every mesh."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cli.administration.inventory.ruamel_io import ensure_map
from utils.manager.credential_key import CREDENTIALS_KEY, SECRETS_KEY
from utils.networks.mesh import APPLICATION_ID, INTERFACES_KEY

from .transport import TRANSPORT_KEYS
from .write import private_key_name

if TYPE_CHECKING:
    from ruamel.yaml.comments import CommentedMap

OWNED_PATHS = (
    *((key,) for key in TRANSPORT_KEYS),
    ("applications", APPLICATION_ID, "networks", INTERFACES_KEY),
    ("applications", APPLICATION_ID, SECRETS_KEY, CREDENTIALS_KEY, private_key_name()),
)

_ABSENT = object()


def _lookup(node: Any, path: tuple[str, ...]) -> Any:
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return _ABSENT
        node = node[key]
    return node


def adopt_host_owned(document: CommentedMap, owner: CommentedMap) -> None:
    """Give *document* the host-owned leaves of *owner*, in place.

    Args:
        document: the host_vars document to rewrite.
        owner: the host_vars document of the host *document* is written for;
            a leaf it lacks is removed from *document* as well.
    """
    for path in OWNED_PATHS:
        value = _lookup(owner, path)
        if value is _ABSENT:
            parent = _lookup(document, path[:-1])
            if isinstance(parent, dict):
                parent.pop(path[-1], None)
            continue
        node = document
        for key in path[:-1]:
            node = ensure_map(node, key)
        node[path[-1]] = value
