"""
Environment:
    MEMBER:              realm username whose membership changes.
    METHOD:              PUT grants the group, DELETE revokes it.
    GROUP_PATH:          Keycloak path of the group.
    KEYCLOAK_URL:        Keycloak base URL.
    MEMBER_REALM:        realm of MEMBER.
    ADMIN_REALM:         realm the administrator signs in to.
    ADMIN_CLIENT_ID:     client the administrator signs in with.
    ADMIN_USERNAME_B64:  base64 administrator username.
    ADMIN_PASSWORD_B64:  base64 administrator password.

Runs inside the broker because curl refuses to resolve the .onion Keycloak URL
of a Tor deployment.
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 60
BASE = os.environ["KEYCLOAK_URL"].rstrip("/")
ADMIN = f"{BASE}/admin/realms/{os.environ['MEMBER_REALM']}"


def secret(name):
    return base64.b64decode(os.environ[name]).decode()


def admin_token():
    with urllib.request.urlopen(  # noqa: S310 - Keycloak URL from the inventory
        f"{BASE}/realms/{os.environ['ADMIN_REALM']}/protocol/openid-connect/token",
        urllib.parse.urlencode(
            {
                "grant_type": "password",
                "client_id": os.environ["ADMIN_CLIENT_ID"],
                "username": secret("ADMIN_USERNAME_B64"),
                "password": secret("ADMIN_PASSWORD_B64"),
            }
        ).encode(),
        timeout=TIMEOUT,
    ) as response:
        return json.loads(response.read())["access_token"]


def call(method, path, token):
    request = urllib.request.Request(f"{ADMIN}{path}", method=method)  # noqa: S310 - Keycloak URL from the inventory
    request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - Keycloak URL from the inventory
            body = response.read()
            return response.status, json.loads(body) if body else None
    except urllib.error.HTTPError as error:
        return error.code, None


token = admin_token()
query = urllib.parse.urlencode({"username": os.environ["MEMBER"], "exact": "true"})
_, users = call("GET", f"/users?{query}", token)
if len(users or []) != 1:
    sys.exit(f"{len(users or [])} users named {os.environ['MEMBER']}")
_, group = call("GET", f"/group-by-path{os.environ['GROUP_PATH']}", token)
if not group:
    sys.exit(f"no group {os.environ['GROUP_PATH']}")
status, _ = call(
    os.environ["METHOD"], f"/users/{users[0]['id']}/groups/{group['id']}", token
)
if status >= 300 and status != 404:
    sys.exit(f"{os.environ['METHOD']} {os.environ['GROUP_PATH']} -> {status}")
