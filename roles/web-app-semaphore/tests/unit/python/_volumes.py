from __future__ import annotations

import re
from typing import Any

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
_USER_ID = re.compile(
    r"^\{\{ lookup\('users', '(?P<key>[^']+)'\)\.(?P<field>uid|gid) \}\}$"
)


def resolve_user_id(value: Any) -> Any:
    """
    Args:
        value: a raw ``uid`` or ``gid`` of ``meta/volumes.yml``.

    Returns:
        The integer the users files declare when ``value`` reads
        ``lookup('users', ...)``; ``value`` unchanged otherwise.
    """
    match = _USER_ID.match(str(value).strip())
    if not match:
        return value
    return int(get_user_defaults()[match["key"]][match["field"]])


def load_volumes() -> dict[str, Any]:
    """
    Returns:
        The role's ``meta/volumes.yml`` with every ``uid`` and ``gid`` that
        reads ``lookup('users', ...)`` resolved to the integer the users files
        declare, as the volume lookup renders it at deploy time.
    """
    volumes = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))
    for entry in volumes.values():
        if not isinstance(entry, dict):
            continue
        for field in ("uid", "gid"):
            if field in entry:
                entry[field] = resolve_user_id(entry[field])
    return volumes
