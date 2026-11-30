"""Provision the Sellbird CRM bridge workflows of n8n, or print one user's keys.

Provisioning prints ``CHANGED`` or ``OK``; the operator mode prints the two
values a workstation inventory needs for one bridge user.

Environment (provisioning):
    N8N_BASE:              origin of the n8n API.
    N8N_OWNER_EMAIL:       owner account email.
    N8N_OWNER_PASSWORD:    owner account password.
    N8N_API_KEY_NAME:      deterministic name of the managed API key.
    N8N_SELLBIRD_PAYLOAD:  JSON ``{"seed", "rate_limit", "users", "e2e", "modules",
                           "bridges", "retired"}`` rendered by
                           ``tasks/utils/sellbird.yml``.

Operator mode:
    ``python3 sellbird.py credentials --user <name> --generation <n>`` with
    the ``sellbird_bridge_seed`` credential on stdin.
"""

import argparse
import hashlib
import hmac
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("N8N_BASE", "").rstrip("/")
EMAIL = os.environ.get("N8N_OWNER_EMAIL", "")
PASSWORD = os.environ.get("N8N_OWNER_PASSWORD", "")
KEY_NAME = os.environ.get("N8N_API_KEY_NAME", "")
PAYLOAD = json.loads(os.environ.get("N8N_SELLBIRD_PAYLOAD") or "{}")

REST = "/rest"
PUBLIC = "/api/v1"
PAGE = 250
HTTP_REQUEST_TYPE = "n8n-nodes-base.httpRequest"
PLACEHOLDERS = {
    "__SELLBIRD_BRIDGE__": "bridge",
    "__SELLBIRD_OPTOUT__": "optout",
}
CRM_BASE_PLACEHOLDER = "__CRM_BASE__"
PURPOSES = ("webhook_secret", "bridge_bearer")

SESSION = {"cookie": ""}


def derive(seed, user, purpose, generation):
    """Return one bridge user's credential, derived from the role's seed.

    Args:
        seed: the ``sellbird_bridge_seed`` credential.
        user: the bridge user name.
        purpose: ``webhook_secret`` or ``bridge_bearer``.
        generation: the user's rotation counter.

    Returns:
        64 hex characters, distinct per user, purpose and generation.
    """
    if not seed:
        raise ValueError("the Sellbird bridge seed is empty")
    message = f"{purpose}:{user}:{int(generation)}".encode()
    return hmac.new(seed.encode(), message, hashlib.sha256).hexdigest()


def bridge_config(seed, users, crm, rate_limit, e2e):
    """Return the CONFIG the Verify and Authorize nodes of one CRM receive.

    Args:
        seed: the ``sellbird_bridge_seed`` credential.
        users: ``{name: {"generation", "crm_users": {crm: id}}}``.
        crm: ``espocrm`` or ``suitecrm``.
        rate_limit: events one user may send per minute.
        e2e: ``{"name", "secret", "bearer", "crm_users": {crm: id}}`` of the
            Playwright test identity, whose secrets are its own and not
            derived from ``seed``.

    Returns:
        ``{"crm", "rate_limit", "users": {name: {"secret", "crm_user"}},
        "bearers": {name: sha256 hex of the bearer}}``; a user without a
        CRM user id for ``crm`` is left out, so its deliveries answer 401.

    Raises:
        ValueError: when a bridge user carries the test identity's name.
    """
    if e2e["name"] in users:
        raise ValueError(f"bridge user {e2e['name']} collides with the test identity")
    credentials = {
        name: (
            str(spec["crm_users"][crm]),
            derive(seed, name, "webhook_secret", spec["generation"]),
            derive(seed, name, "bridge_bearer", spec["generation"]),
        )
        for name, spec in sorted(users.items())
        if (spec.get("crm_users") or {}).get(crm)
    }
    if (e2e.get("crm_users") or {}).get(crm):
        credentials[e2e["name"]] = (
            str(e2e["crm_users"][crm]),
            e2e["secret"],
            e2e["bearer"],
        )
    return {
        "crm": crm,
        "rate_limit": int(rate_limit),
        "users": {
            name: {"secret": secret, "crm_user": crm_user}
            for name, (crm_user, secret, _) in credentials.items()
        },
        "bearers": {
            name: hashlib.sha256(bearer.encode()).hexdigest()
            for name, (_, _, bearer) in credentials.items()
        },
    }


def _substitute(value, replacements):
    if isinstance(value, dict):
        return {key: _substitute(item, replacements) for key, item in value.items()}
    if isinstance(value, list):
        return [_substitute(item, replacements) for item in value]
    if isinstance(value, str):
        for token, text in replacements.items():
            value = value.replace(token, text)
    return value


def compose(template, modules, config, base_url, credential):
    """Return a checked-in bridge workflow with its runtime parts filled in.

    Args:
        template: the decoded ``files/workflows/sellbird-<crm>.json``.
        modules: ``{"bridge": source, "optout": source}`` of the Code nodes.
        config: the CONFIG :func:`bridge_config` built for this CRM.
        base_url: origin of the CRM API, reachable from n8n.
        credential: ``{"id", "name"}`` of the n8n credential holding the CRM
            API credential.

    Returns:
        The workflow as the public API accepts it.
    """
    config_line = f"CONFIG = json.loads({json.dumps(json.dumps(config))})"
    replacements = {
        token: f"import json\n{modules[module]}\n{config_line}"
        for token, module in PLACEHOLDERS.items()
    }
    replacements[CRM_BASE_PLACEHOLDER] = base_url.rstrip("/")
    workflow = _substitute(template, replacements)
    for node in workflow["nodes"]:
        if node["type"] == HTTP_REQUEST_TYPE:
            node["credentials"] = {node["parameters"]["genericAuthType"]: credential}
    return {key: workflow[key] for key in ("name", "settings", "nodes", "connections")}


def call(path, method="GET", payload=None, api_key=None):
    """Return ``(status, body)`` of one n8n API call.

    Args:
        path: API path below the n8n origin.
        method: HTTP method.
        payload: JSON-serialisable request body, or None.
        api_key: public-API key; omitted calls ride the owner cookie instead.
    """
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(  # noqa: S310 - fixed http:// base from N8N_BASE, no user-supplied scheme
        f"{BASE}{path}", data=data, method=method
    )
    request.add_header("Content-Type", "application/json")
    if api_key:
        request.add_header("X-N8N-API-KEY", api_key)
    elif SESSION["cookie"]:
        request.add_header("Cookie", SESSION["cookie"])
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed http:// base from N8N_BASE
            for header in response.headers.get_all("Set-Cookie") or []:
                if header.startswith("n8n-auth="):
                    SESSION["cookie"] = header.split(";", 1)[0]
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")


def records(body, what):
    """Return the records of a list response.

    Args:
        body: decoded body: ``{"data": [...]}``, a bare list, or the paged
            ``{"data": {"items": [...]}}`` of n8n 2.
        what: noun naming the collection, for the failure message.
    """
    listed = body.get("data", body) if isinstance(body, dict) else body
    if isinstance(listed, dict) and "items" in listed:
        listed = listed["items"]
    if listed is None:
        return []
    if not isinstance(listed, list) or not all(
        isinstance(item, dict) for item in listed
    ):
        sys.exit(f"FAILED listing {what}: expected records")
    return listed


def login():
    status, _ = call(
        f"{REST}/login",
        method="POST",
        payload={"emailOrLdapLoginId": EMAIL, "password": PASSWORD},
    )
    if status != 200:
        sys.exit(f"FAILED logging in as {EMAIL}: {status}")


def api_key():
    """Return ``(secret, id)`` of a public-API key minted for this run alone."""
    query = urllib.parse.urlencode({"label": KEY_NAME, "take": PAGE, "skip": 0})
    status, body = call(f"{REST}/api-keys?{query}")
    if status != 200:
        sys.exit(f"FAILED listing api keys: {status}")
    for key in records(body, "api keys"):
        if key.get("label") == KEY_NAME:
            call(f"{REST}/api-keys/{key['id']}", method="DELETE")
    status, body = call(
        f"{REST}/api-keys",
        method="POST",
        payload={
            "label": KEY_NAME,
            "scopes": [
                "workflow:create",
                "workflow:read",
                "workflow:update",
                "workflow:delete",
                "workflow:list",
                "workflow:activate",
                "workflow:deactivate",
            ],
            "expiresAt": None,
        },
    )
    if status not in (200, 201):
        sys.exit(f"FAILED creating api key {KEY_NAME}: {status}")
    created = body.get("data", body) if isinstance(body, dict) else {}
    return str(created["rawApiKey"]), str(created["id"])


def upsert_credential(spec):
    """Create or overwrite one managed CRM credential.

    Args:
        spec: ``{"name", "type", "data"}`` of the credential.

    Returns:
        ``({"id", "name"}, created)``.
    """
    status, body = call(f"{REST}/credentials")
    if status != 200:
        sys.exit(f"FAILED listing credentials: {status}")
    matches = [
        item
        for item in records(body, "credentials")
        if item.get("name") == spec["name"]
    ]
    if len(matches) > 1:
        sys.exit(f"FAILED: {len(matches)} credentials named {spec['name']}")
    if not matches:
        status, body = call(f"{REST}/credentials", method="POST", payload=spec)
        if status not in (200, 201):
            sys.exit(f"FAILED creating {spec['name']}: {status}")
        created = body.get("data", body) if isinstance(body, dict) else {}
        return {"id": str(created["id"]), "name": spec["name"]}, True
    status, _ = call(
        f"{REST}/credentials/{matches[0]['id']}", method="PATCH", payload=spec
    )
    if status != 200:
        sys.exit(f"FAILED updating {spec['name']}: {status}")
    return {"id": str(matches[0]["id"]), "name": spec["name"]}, False


def workflows_named(key, name):
    """Return every workflow whose name equals ``name`` exactly.

    Args:
        key: the public-API key.
        name: the managed workflow name, which is its ownership marker.
    """
    found = []
    query = {"name": name, "limit": PAGE}
    while True:
        status, body = call(
            f"{PUBLIC}/workflows?{urllib.parse.urlencode(query)}", api_key=key
        )
        if status != 200:
            sys.exit(f"FAILED listing workflows: {status}")
        found.extend(f for f in records(body, "workflows") if f.get("name") == name)
        cursor = body.get("nextCursor") if isinstance(body, dict) else None
        if not cursor:
            return found
        query = {"name": name, "cursor": cursor}


def upsert_workflow(key, payload):
    """Create or reconcile one managed bridge workflow, then activate it.

    Args:
        key: the public-API key.
        payload: the composed workflow.

    Returns:
        ``True`` when the workflow was created or its nodes changed.
    """
    matches = workflows_named(key, payload["name"])
    if len(matches) > 1:
        sys.exit(f"FAILED: {len(matches)} workflows named {payload['name']}")
    if not matches:
        status, body = call(
            f"{PUBLIC}/workflows", method="POST", payload=payload, api_key=key
        )
        if status not in (200, 201) or not isinstance(body, dict) or "id" not in body:
            sys.exit(f"FAILED creating {payload['name']}: {status}")
        workflow_id, changed = body["id"], True
    else:
        workflow_id = matches[0]["id"]
        changed = matches[0].get("nodes") != payload["nodes"] or not matches[0].get(
            "active"
        )
        status, _ = call(
            f"{PUBLIC}/workflows/{workflow_id}",
            method="PUT",
            payload=payload,
            api_key=key,
        )
        if status != 200:
            sys.exit(f"FAILED updating {payload['name']}: {status}")
    status, _ = call(
        f"{PUBLIC}/workflows/{workflow_id}/activate", method="POST", api_key=key
    )
    if status != 200:
        sys.exit(f"FAILED activating {payload['name']}: {status}")
    return changed


def retire(key, name):
    """Delete the managed workflow of a CRM that is no longer deployed.

    Args:
        key: the public-API key.
        name: the managed workflow name.

    Returns:
        ``True`` when a workflow was deleted.
    """
    deleted = False
    for flow in workflows_named(key, name):
        status, _ = call(
            f"{PUBLIC}/workflows/{flow['id']}", method="DELETE", api_key=key
        )
        if status != 200:
            sys.exit(f"FAILED deleting {name}: {status}")
        deleted = True
    return deleted


def provision():
    login()
    key, key_id = api_key()
    changed = False
    for bridge in PAYLOAD.get("bridges", []):
        reference, created = upsert_credential(bridge["credential"])
        config = bridge_config(
            PAYLOAD["seed"],
            PAYLOAD["users"],
            bridge["crm"],
            PAYLOAD["rate_limit"],
            PAYLOAD["e2e"],
        )
        workflow = compose(
            bridge["template"],
            PAYLOAD["modules"],
            config,
            bridge["base_url"],
            reference,
        )
        changed = upsert_workflow(key, workflow) or created or changed
    for name in PAYLOAD.get("retired", []):
        changed = retire(key, name) or changed
    status, _ = call(f"{REST}/api-keys/{key_id}", method="DELETE")
    if status != 200:
        sys.exit(f"FAILED revoking api key {KEY_NAME}: {status}")
    print("CHANGED" if changed else "OK")


def print_credentials(argv, stdin):
    """Print one bridge user's workstation credentials.

    Args:
        argv: ``["--user", <name>, "--generation", <n>]``.
        stdin: stream whose first line is the bridge seed.
    """
    parser = argparse.ArgumentParser(prog="sellbird.py credentials")
    parser.add_argument("--user", required=True)
    parser.add_argument("--generation", type=int, required=True)
    args = parser.parse_args(argv)
    seed = stdin.readline().strip()
    for purpose in PURPOSES:
        print(f"{purpose}: {derive(seed, args.user, purpose, args.generation)}")


def main():
    if sys.argv[1:2] == ["credentials"]:
        print_credentials(sys.argv[2:], sys.stdin)
        return
    provision()


if __name__ == "__main__":
    main()
