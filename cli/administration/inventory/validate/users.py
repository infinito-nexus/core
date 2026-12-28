"""User-block validation: inventory user keys vs declared user defaults."""

from __future__ import annotations

import sys

from cli.administration.inventory.user_renames import (
    MIGRATION_COMMAND,
    RENAMED_USER_KEYS,
    RETIRED_USER_KEYS,
)


def compare_user_keys(users, user_defaults, source) -> list[str]:
    errs: list[str] = []
    for user, conf in users.items():
        if user in RENAMED_USER_KEYS:
            errs.append(
                f"{source}: user key '{user}' was renamed to "
                f"'{RENAMED_USER_KEYS[user]}'; run `{MIGRATION_COMMAND}` to move "
                "its pinned values before deploying"
            )
            continue
        if user in RETIRED_USER_KEYS:
            errs.append(
                f"{source}: no role uses the user key '{user}' any more; run "
                f"`{MIGRATION_COMMAND}` to remove it before deploying"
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
