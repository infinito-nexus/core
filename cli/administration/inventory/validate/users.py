"""User-block validation: inventory user keys vs declared user defaults."""

from __future__ import annotations

import sys
from pathlib import Path

from cli.administration.inventory.user_renames import (
    MIGRATION_COMMAND,
    RENAMED_USER_KEYS,
)


def _rename_advice(source: str) -> str:
    """
    Args:
        source: the file that holds the old key.
    Returns:
        What moves the pinned values; the command reads host_vars/<host>.yml alone.
    """
    if Path(source).parent.name == "host_vars":
        return f"run `{MIGRATION_COMMAND}` to move its pinned values before deploying"
    return "rename the key in this file by hand before deploying"


def compare_user_keys(users, user_defaults, source) -> list[str]:
    errs: list[str] = []
    for user, conf in users.items():
        if user in RENAMED_USER_KEYS:
            errs.append(
                f"{source}: user key '{user}' was renamed to "
                f"'{RENAMED_USER_KEYS[user]}'; {_rename_advice(source)}"
            )
            continue
        if user not in user_defaults:
            if not (isinstance(conf, dict) and conf.get("username")):
                print(f"Warning: {source}: Unknown user '{user}'", file=sys.stderr)
            continue
        def_conf = user_defaults[user]
        for key in conf:
            if key in ("password", "credentials"):
                continue
            if key not in def_conf:
                errs.append(f"Missing default for user '{user}': key '{key}'")
    return errs
