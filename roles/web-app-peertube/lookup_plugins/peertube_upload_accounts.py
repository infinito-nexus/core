"""Lookup ``peertube_upload_accounts``: the upload accounts of the inventory, joined with their users.

Usage, through the constant in ``vars/main.yml``:

    PEERTUBE_UPLOAD_ACCOUNTS: "{{ lookup('peertube_upload_accounts', <the list of the inventory>) }}"

Terms:
    0) the list ``services.peertube.uploaders``, entries ``{user, channel, storage}``

Returns:
    ``accounts``: ``[{key, username, email, password, channel, quota}]``, the quota in bytes.
    ``problems``: one sentence per entry the deploy must refuse; it names the key, or the position of an entry
        whose user or channel is no text, and never a password.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ansible.errors import AnsibleError
from ansible.module_utils.common.text.formatters import human_to_bytes
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache.base import _resolve_override_mapping

ENTRY_FIELDS = ("user", "channel", "storage")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 50
PASSWORD_MAX_BYTES = 72


def _quota(storage: Any) -> int:
    try:
        return human_to_bytes(storage)
    except ValueError:
        return 0


def password_problem_of(key: str, password: Any, override: Any) -> str | None:
    """Return why the password of one named account cannot be used, or None.

    Args:
        key: the user key the entry names.
        password: the password of the user, as ``lookup('users')`` returns it.
        override: what the inventory alone says about the user.
    """
    pinned = isinstance(override, Mapping) and override.get("password")
    if not pinned or not password:
        return f"users.{key} has no pinned password"
    if isinstance(password, (Mapping, list)):
        return f"the password of users.{key} is no text"
    text = str(password)
    if len(text) < PASSWORD_MIN_LENGTH:
        return f"the password of users.{key} is shorter than the {PASSWORD_MIN_LENGTH} characters PeerTube wants"
    if len(text) > PASSWORD_MAX_LENGTH or len(text.encode()) > PASSWORD_MAX_BYTES:
        return f"the password of users.{key} is longer than the {PASSWORD_MAX_LENGTH} characters or {PASSWORD_MAX_BYTES} bytes PeerTube takes"
    return None


def problem_of(key: str, quota: int, users: Mapping, pinned: Mapping) -> str | None:
    """Return why the deploy must refuse one named account, or None.

    Args:
        key: the user key the entry names.
        quota: the storage limit in bytes.
        users: every user, as ``lookup('users')`` returns them.
        pinned: the ``users`` mapping of the inventory alone.
    """
    if quota <= 0:
        return f"the upload account {key} needs a storage limit such as 20G"
    user = users.get(key)
    if user is None:
        return f"the upload account {key} has no entry users.{key}"
    if user["accounts"]:
        return f"users.{key} lists an account of the platform; an upload account needs accounts: []"
    if not user.get("username") or not isinstance(user["username"], str):
        return f"users.{key} needs a username that is text"
    return password_problem_of(key, user.get("password"), pinned.get(key))


def resolve(entries: Any, users: Mapping, pinned: Mapping) -> dict[str, list]:
    """Return the ``accounts`` and ``problems`` of the module description.

    Args:
        entries: the list of the inventory.
        users: every user, as ``lookup('users')`` returns them.
        pinned: the ``users`` mapping of the inventory alone.
    """
    accounts: list[dict[str, Any]] = []
    problems: list[str] = []
    for position, entry in enumerate(entries, start=1):
        if not isinstance(entry, Mapping) or set(entry) != set(ENTRY_FIELDS):
            problems.append(
                f"upload account {position} needs exactly the fields {', '.join(ENTRY_FIELDS)}"
            )
            continue
        key, channel = entry["user"], entry["channel"]
        if not isinstance(key, str) or not isinstance(channel, str):
            problems.append(
                f"upload account {position} needs a user and a channel that are text"
            )
            continue
        quota = _quota(entry["storage"])
        problem = problem_of(key, quota, users, pinned)
        if problem is None and users[key]["username"] in [
            account["username"] for account in accounts
        ]:
            problem = (
                f"the upload account {key} names a username the list already holds"
            )
        if problem is not None:
            problems.append(problem)
            continue
        accounts.append(
            {
                "key": key,
                "username": users[key]["username"],
                "email": users[key]["email"],
                "password": str(users[key]["password"]),
                "channel": channel,
                "quota": quota,
            }
        )
    return {"accounts": accounts, "problems": problems}


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, list]]:
        if len(terms) != 1 or not isinstance(terms[0], (list, tuple)):
            raise AnsibleError(
                "peertube_upload_accounts expects the list services.peertube.uploaders"
            )
        templar = getattr(self, "_templar", None)
        variables = variables or getattr(templar, "available_variables", {}) or {}
        users = lookup_loader.get(
            "users", loader=getattr(self, "_loader", None), templar=templar
        ).run([], variables=variables, **kwargs)[0]
        pinned = _resolve_override_mapping(variables, "users", templar=templar)
        return [resolve(terms[0], users, pinned)]
