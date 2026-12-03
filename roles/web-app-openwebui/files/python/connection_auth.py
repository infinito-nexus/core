"""``OPENAI_API_CONFIGS`` is not read from the environment, so the deploy sets
``auth_type: system_oauth`` through the admin API: Open WebUI then sends the
caller's Keycloak access token to that connection instead of a static key.

The same entry pins ``model_ids``. Open WebUI 0.11.1 then builds the
connection's model list from them and never fetches ``<url>/models``
(``get_all_models_responses`` in ``backend/open_webui/routers/openai.py``),
so that endpoint can require a token although the global model refresh runs
without the user's OAuth session.

Environment:
    OPENWEBUI_BASE:                     in-container Open WebUI base URL.
    OPENWEBUI_ADMIN_EMAIL:              administrator to take or mint an API key for.
    OPENWEBUI_ADMIN_NAME:               its display name when it has to be created.
    OPENWEBUI_ADMIN_PASSWORD:           its password when it has to be created.
    OPENWEBUI_SYSTEM_OAUTH_CONNECTIONS: JSON object, base URL of every connection
                                        that forwards the caller's token to the
                                        model ids it serves.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app/backend")

AUTH_TYPE = "system_oauth"
CONFIG_FIELDS = (
    "ENABLE_OPENAI_API",
    "OPENAI_API_BASE_URLS",
    "OPENAI_API_KEYS",
    "OPENAI_API_CONFIGS",
)


def with_system_oauth(
    config: dict, connections: dict[str, list[str]]
) -> tuple[dict, bool]:
    """
    Args:
        config: the answer of ``GET /openai/config``.
        connections: base URL of every connection that forwards the caller's
            token, to the model ids that connection serves.

    Returns:
        The config to post back with ``auth_type: system_oauth`` and exactly
        those ``model_ids`` on every connection of ``connections`` and nothing
        else touched, and whether that differs from ``config``.
    """
    base_urls = list(config.get("OPENAI_API_BASE_URLS") or [])
    missing = sorted(set(connections) - set(base_urls))
    if missing:
        raise LookupError(f"no OpenAI connection for {missing}")
    configs = {
        str(key): dict(value)
        for key, value in (config.get("OPENAI_API_CONFIGS") or {}).items()
    }
    changed = False
    for index, url in enumerate(base_urls):
        if url not in connections:
            continue
        entry = configs.setdefault(str(index), {})
        wanted = {"auth_type": AUTH_TYPE, "model_ids": list(connections[url])}
        if any(entry.get(key) != value for key, value in wanted.items()):
            entry.update(wanted)
            changed = True
    updated = {field: config.get(field) for field in CONFIG_FIELDS}
    updated["OPENAI_API_CONFIGS"] = configs
    return updated, changed


async def resolve_api_key():
    from open_webui.models.auths import Auths
    from open_webui.models.users import Users
    from open_webui.utils.auth import get_password_hash

    existing = (await Users.get_users()).get("users") or []
    admin = next((user for user in existing if user.role == "admin"), None)
    if admin is None:
        admin = await Auths.insert_new_auth(
            email=os.environ["OPENWEBUI_ADMIN_EMAIL"].lower(),
            password=await get_password_hash(os.environ["OPENWEBUI_ADMIN_PASSWORD"]),
            name=os.environ["OPENWEBUI_ADMIN_NAME"],
            role="admin",
        )
    if admin is None:
        sys.exit("FAILED: no administrator exists and one could not be created")
    key = await Users.get_user_api_key_by_id(admin.id)
    if key:
        return admin.id, key, False
    key = f"sk-{secrets.token_hex(32)}"
    if not await Users.update_user_api_key_by_id(admin.id, key):
        sys.exit(f"FAILED: could not mint an API key for {admin.id}")
    return admin.id, key, True


async def drop_api_key(user_id):
    from open_webui.models.users import Users

    await Users.delete_user_api_key_by_id(user_id)


def call(url, key, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(  # noqa: S310 - fixed http:// base from the environment, no user-supplied scheme
        url, data=data, method="POST" if data else "GET"
    )
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed http:// base from the environment, no user-supplied scheme
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")


def converge(key):
    base = os.environ["OPENWEBUI_BASE"].rstrip("/")
    connections = json.loads(os.environ["OPENWEBUI_SYSTEM_OAUTH_CONNECTIONS"])
    status, current = call(f"{base}/openai/config", key)
    if status != 200:
        sys.exit(f"FAILED reading the OpenAI connections: {status}")
    try:
        updated, changed = with_system_oauth(current, connections)
    except LookupError as error:
        sys.exit(f"FAILED: {error}")
    if not changed:
        return False
    status, _body = call(f"{base}/openai/config/update", key, updated)
    if status != 200:
        sys.exit(f"FAILED writing the OpenAI connections: {status}")
    return True


if __name__ == "__main__":
    admin_id, api_key, minted = asyncio.run(resolve_api_key())
    try:
        result = converge(api_key)
    finally:
        if minted:
            asyncio.run(drop_api_key(admin_id))
    print("CHANGED" if result else "OK")
