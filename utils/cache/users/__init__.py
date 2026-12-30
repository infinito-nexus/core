"""User-domain cache: defs, hydration, materialization, merged lookup.

Owns `_USERS_DEFAULTS_CACHE` and `_MERGED_USERS_CACHE`. Public API:
`get_user_defaults`, `get_merged_users`, `get_lazy_users`. The Ansible-facing `users`
lookup plugin reads a named user through `get_lazy_users` and the whole map
through `get_merged_users`.
"""

from __future__ import annotations

import copy
import glob
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.cache import forks
from utils.cache import tokens as _tokens
from utils.cache.base import (
    _RENDER_GUARD,
    _cache_key,
    _deep_merge,
    _resolve_override_mapping,
    _resolve_roles_dir,
    _stable_variables_signature,
)
from utils.cache.carrier import _carried_users, merged_users_cache_key
from utils.cache.users.accounts import holds_directory_only
from utils.cache.users.email_policy import apply_email_policy as _apply_email_policy
from utils.cache.users.forwards import validate_forwards as _validate_forwards
from utils.cache.users.lazy import LazyUsers
from utils.cache.users.placeholders import (
    substitute_primary_domain_placeholder as _substitute_primary_domain_placeholder,
)
from utils.cache.users.placeholders import (
    substitute_scalar_placeholders as _substitute_scalar_placeholders,
)
from utils.cache.users.reservations import (
    materialize_domain_label_reservations as _materialize_domain_label_reservations,
)
from utils.cache.users.scope import is_container_scoped as _is_container_scoped
from utils.cache.users.scope import (
    validate_container_keys as _validate_container_keys,
)
from utils.cache.users.scope import (
    validate_container_overrides as _validate_container_overrides,
)
from utils.cache.users.scope import validate_redeclaration as _validate_redeclaration
from utils.cache.users.scope import validate_role_scopes as _validate_role_scopes
from utils.cache.yaml import load_yaml as _load_yaml_cached
from utils.mail.policy import POLICY_MAILBOX, resolve_policy
from utils.manager.value_generator import USER_PASSWORD_LENGTH
from utils.roles.mapping import ROLE_FILE_META_USERS

if TYPE_CHECKING:
    import os

# Exception: never drop an entry; freeing it shifts every later allocated uid,
# which Keycloak stores as the LDAP uidNumber (1020: nobody before 65534).
RETIRED_UIDS = frozenset({1020})

_USERS_DEFAULTS_CACHE: dict[str, dict[str, Any]] = {}
_MERGED_USERS_CACHE: dict[tuple, Mapping[str, Any]] = {}
FALLBACK_USER_PASSWORD = f"{{{{ {USER_PASSWORD_LENGTH} | user_password }}}}"


def _merge_users(
    defaults: Mapping[str, Any],
    overrides: Mapping[str, Any] | None,
) -> dict[str, Any]:
    merged = {key: copy.deepcopy(value) for key, value in defaults.items()}
    for key, value in (overrides or {}).items():
        merged[key] = _deep_merge(merged.get(key, {}), value)
    return merged


def _derive_accounts(roles: Any) -> list[str]:
    roles = roles if isinstance(roles, (list, tuple)) else []
    return (
        ["mailbox", "identity"]
        if ("bot" in roles or "administrator" in roles)
        else ["identity"]
    )


def _apply_account_defaults(users: dict[str, Any]) -> dict[str, Any]:
    for key, user in users.items():
        if not isinstance(user, dict):
            continue
        if "email" not in user:
            user["email"] = f"{user.get('username', key)}@{{{{ DOMAIN_PRIMARY }}}}"
        if user.get("accounts") is None:
            user["accounts"] = _derive_accounts(user.get("roles", []))
        if "forward" not in user:
            user["forward"] = ""
    return users


def _compute_reserved_usernames(roles_dir: Path) -> list[str]:
    reserved: set[str] = set()
    for role_dir in roles_dir.iterdir():
        if not role_dir.is_dir():
            continue
        candidate = role_dir.name.rsplit("-", 1)[-1]
        if candidate.isalnum() and candidate.islower():
            reserved.add(candidate)
    return sorted(reserved)


def _load_user_defs(roles_dir: Path) -> OrderedDict[str, dict[str, Any]]:
    pattern = str(Path(str(roles_dir)) / f"*/{ROLE_FILE_META_USERS}")
    files = sorted(glob.glob(pattern))
    merged: OrderedDict[str, dict[str, Any]] = OrderedDict()

    for filepath in files:
        users = _load_yaml_cached(Path(filepath), default_if_missing={})
        if not isinstance(users, dict):
            continue
        _validate_role_scopes(users, filepath)

        for key, overrides in users.items():
            if not isinstance(overrides, dict):
                raise TypeError(f"Invalid definition for user '{key}' in {filepath}")

            if key not in merged:
                merged[key] = copy.deepcopy(overrides)
                continue

            existing = merged[key]
            _validate_redeclaration(key, existing, overrides, filepath)
            for field, value in overrides.items():
                if field not in existing:
                    existing[field] = copy.deepcopy(value)
                    continue
                current = existing[field]
                if isinstance(current, dict) and isinstance(value, dict):
                    for sub_key, sub_value in value.items():
                        if sub_key in current and current[sub_key] != sub_value:
                            raise ValueError(
                                f"Conflict for user '{key}': field '{field}.{sub_key}' has "
                                f"existing value '{current[sub_key]}', tried to set "
                                f"'{sub_value}' in {filepath}"
                            )
                        current[sub_key] = copy.deepcopy(sub_value)
                    continue
                if current != value:
                    raise ValueError(
                        f"Conflict for user '{key}': field '{field}' has existing value "
                        f"'{current}', tried to set '{value}' in {filepath}"
                    )

    _validate_container_keys(merged)
    return merged


def _build_users(
    defs: OrderedDict[str, dict[str, Any]],
    primary_domain: str,
    start_id: int,
    become_pwd: str,
) -> OrderedDict[str, dict[str, Any]]:
    users: OrderedDict[str, dict[str, Any]] = OrderedDict()
    used_uids = set(RETIRED_UIDS)

    for key, overrides in defs.items():
        if "uid" in overrides and not _is_container_scoped(overrides):
            uid = overrides["uid"]
            if uid in used_uids:
                raise ValueError(f"Duplicate uid {uid} for user '{key}'")
            used_uids.add(uid)

    next_uid = start_id

    def allocate_uid() -> int:
        nonlocal next_uid
        while next_uid in used_uids:
            next_uid += 1
        free_uid = next_uid
        used_uids.add(free_uid)
        next_uid += 1
        return free_uid

    allocated = {
        key: overrides["uid"] if "uid" in overrides else allocate_uid()
        for key, overrides in sorted(
            defs.items(),
            key=lambda item: holds_directory_only(item[1].get("accounts") or []),
        )
    }

    for key, overrides in defs.items():
        username = overrides.get("username", key)
        firstname = overrides.get("firstname", f"{username}")
        lastname = overrides.get("lastname", f"{primary_domain}")
        email = overrides.get("email", f"{username}@{primary_domain}")
        description = overrides.get(
            "description", f"Created by Infinito.Nexus Ansible for {primary_domain}"
        )
        roles = overrides.get("roles", [])
        application_roles = overrides.get("application_roles", {})
        declared_password = overrides.get("password", become_pwd)
        password = (
            become_pwd if isinstance(declared_password, dict) else declared_password
        )
        accounts = overrides.get("accounts")
        if accounts is None:
            accounts = _derive_accounts(roles)
        forward = overrides.get("forward", "")
        tokens = overrides.get("tokens", {})
        authorized_keys = overrides.get("authorized_keys", [])

        uid = allocated[key]
        gid = overrides.get("gid", uid)

        users[key] = {
            "username": username,
            "firstname": firstname,
            "lastname": lastname,
            "email": email,
            "password": password,
            "uid": uid,
            "gid": gid,
            "roles": roles,
            "application_roles": application_roles,
            "tokens": tokens,
            "authorized_keys": authorized_keys,
            "accounts": accounts,
            "forward": forward,
            "description": description,
        }
        if "scope" in overrides:
            users[key]["scope"] = overrides["scope"]

    seen_usernames: set[str] = set()
    seen_emails: set[str] = set()
    for entry in users.values():
        if _is_container_scoped(entry):
            continue
        username = entry["username"]
        email = entry["email"]
        if username in seen_usernames:
            raise ValueError(f"Duplicate username '{username}' in merged users")
        if email in seen_emails:
            raise ValueError(f"Duplicate email '{email}' in merged users")
        seen_usernames.add(username)
        seen_emails.add(email)

    _validate_forwards(users)
    return users


def _hydrate_users_tokens(
    users: Mapping[str, Any] | None,
    store_users: Mapping[str, Any] | None,
) -> dict[str, Any]:
    def _as_stripped(value: Any) -> str | None:
        if value is None:
            return None
        return str(value).strip()

    def _is_effectively_empty(value: Any) -> bool:
        stripped = _as_stripped(value)
        return stripped is None or stripped == ""

    out: dict[str, Any] = copy.deepcopy(dict(users or {}))
    if not store_users:
        return out

    for user_key, user_data in store_users.items():
        if not isinstance(user_data, Mapping):
            continue
        store_tokens = user_data.get("tokens", {})
        if not isinstance(store_tokens, Mapping):
            continue

        out_user = copy.deepcopy(dict(out.get(user_key, {}) or {}))
        out_tokens = copy.deepcopy(dict(out_user.get("tokens", {}) or {}))

        for app_id, store_token in store_tokens.items():
            token = _as_stripped(store_token)
            if token is None or token == "":
                continue
            if _is_effectively_empty(out_tokens.get(app_id)):
                out_tokens[app_id] = token

        out_user["tokens"] = out_tokens
        out[user_key] = out_user

    return out


def get_user_defaults(
    *, roles_dir: str | os.PathLike[str] | None = None
) -> dict[str, Any]:
    resolved_roles_dir = _resolve_roles_dir(roles_dir=roles_dir)
    key = _cache_key(resolved_roles_dir)
    cached = _USERS_DEFAULTS_CACHE.get(key)
    if cached is None:
        definitions = _load_user_defs(resolved_roles_dir)
        for reserved_username in _compute_reserved_usernames(resolved_roles_dir):
            declared = definitions.get(reserved_username)
            if declared is None:
                definitions[reserved_username] = {"accounts": []}
            elif _is_container_scoped(declared):
                definitions[f"reserved_{reserved_username}"] = {
                    "username": reserved_username,
                    "accounts": [],
                }
        built = _build_users(
            definitions,
            primary_domain="{{ DOMAIN_PRIMARY }}",
            start_id=1001,
            become_pwd=FALLBACK_USER_PASSWORD,
        )
        cached = {key: built[key] for key in sorted(built)}
        _USERS_DEFAULTS_CACHE[key] = cached
        forks.REPORTS.built(__name__, "_USERS_DEFAULTS_CACHE", key, cached)
    return copy.deepcopy(cached)


def _with_domain_variables(
    variables: dict[str, Any] | None, templar: Any
) -> dict[str, Any]:
    """
    Args:
        variables: the caller's variables, left unchanged.
        templar: the Ansible templar whose available variables fill a
            missing ``DOMAIN_PRIMARY`` or ``SYSTEM_EMAIL_DOMAIN``, or None.

    Returns:
        A copy of ``variables`` with both domain keys filled where a source
        holds them; ``DOMAIN_PRIMARY`` falls back to ``SYSTEM_EMAIL_DOMAIN``.
    """
    variables = dict(variables or {})
    if templar is not None:
        templar_avail = getattr(templar, "available_variables", None) or {}
        for key in ("DOMAIN_PRIMARY", "SYSTEM_EMAIL_DOMAIN"):
            if not variables.get(key) and templar_avail.get(key):
                variables[key] = templar_avail[key]
    if not variables.get("DOMAIN_PRIMARY") and variables.get("SYSTEM_EMAIL_DOMAIN"):
        variables["DOMAIN_PRIMARY"] = variables["SYSTEM_EMAIL_DOMAIN"]
    return variables


def get_lazy_users(
    *,
    variables: dict[str, Any] | None = None,
    roles_dir: str | os.PathLike[str] | None = None,
    templar: Any = None,
) -> Mapping[str, Any]:
    """Return the users of *variables*, rendering none of them yet.

    Args:
        variables: the variables scope; the ``users`` overrides, the domains
            and the token store shape the payload.
        roles_dir: roles tree to build from, defaulting to the project's own.
        templar: the templar to render with; ``None`` renders nothing.

    Returns:
        The carried payload when the carrier key matches, the unrendered
        users inside a render of users, else the cached
        :class:`LazyUsers` of the key.
    """
    source_variables = variables
    variables = _with_domain_variables(variables, templar)

    resolved_roles_dir = _resolve_roles_dir(roles_dir=roles_dir)
    tokens_file = _tokens.resolve_tokens_file(variables)
    snapshot = _tokens.snapshot(variables)
    overrides = _resolve_override_mapping(variables, "users", templar=templar)
    policy = resolve_policy(
        _resolve_override_mapping(variables, "applications", templar=templar)
    )
    cache_key = (
        _cache_key(resolved_roles_dir),
        _stable_variables_signature(source_variables),
        _tokens.store_signature(variables, tokens_file),
        templar is not None,
        policy,
    )
    cached = _MERGED_USERS_CACHE.get(cache_key)
    if isinstance(cached, LazyUsers) and cached.rendering:
        return cached.nested
    if cached is not None:
        return cached

    if templar is not None and source_variables:
        carried = _carried_users(
            source_variables,
            merged_users_cache_key(source_variables, roles_dir=resolved_roles_dir),
        )
        if carried is not None:
            _MERGED_USERS_CACHE[cache_key] = carried
            return carried

    defaults = get_user_defaults(roles_dir=roles_dir)
    _validate_container_overrides(defaults, overrides)

    merged = _apply_email_policy(
        _apply_account_defaults(_merge_users(defaults, overrides)),
        policy == POLICY_MAILBOX,
    )
    _validate_forwards(merged)
    hydrated = _hydrate_users_tokens(
        merged,
        dict(snapshot)
        if snapshot is not None
        else _tokens.load_store_users(tokens_file),
    )

    if getattr(_RENDER_GUARD, "users", False):
        return hydrated

    _RENDER_GUARD.users = True
    try:
        materialized = _materialize_domain_label_reservations(
            hydrated,
            variables,
            templar=templar,
        )
        materialized = _substitute_primary_domain_placeholder(
            materialized, variables, templar=templar
        )
        materialized = _substitute_scalar_placeholders(
            materialized, variables, templar=templar
        )
    finally:
        _RENDER_GUARD.users = False

    users = LazyUsers(
        materialized, nested=hydrated, variables=variables, templar=templar
    )
    _MERGED_USERS_CACHE[cache_key] = users
    return users


def get_merged_users(
    *,
    variables: dict[str, Any] | None = None,
    roles_dir: str | os.PathLike[str] | None = None,
    templar: Any = None,
) -> dict[str, Any]:
    """Return every user of *variables* rendered; arguments of `get_lazy_users`."""
    users = get_lazy_users(variables=variables, roles_dir=roles_dir, templar=templar)
    return users.materialize() if isinstance(users, LazyUsers) else users


def _reset() -> None:
    _USERS_DEFAULTS_CACHE.clear()
    _MERGED_USERS_CACHE.clear()
    _tokens._reset()
