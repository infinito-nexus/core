from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SETTINGS_FILE = "roles/web-app-n8n/tasks/utils/mcp.yml"


def setting(name):
    """
    Args:
        name: environment variable name.

    Returns:
        The non-empty value.

    Raises:
        SystemExit: when the variable is unset, naming where to set it.
    """
    value = os.environ.get(name)
    if not value:
        sys.exit(f"FAILED: {name} is unset; set it in {SETTINGS_FILE}")
    return value


BASE = setting("N8N_BASE").rstrip("/")
EMAIL = setting("N8N_OWNER_EMAIL")
PASSWORD = setting("N8N_OWNER_PASSWORD")
KEY_NAME = setting("N8N_API_KEY_NAME")
PROBE_NAME = setting("N8N_MCP_PROBE_WORKFLOW")
PROVIDERS = json.loads(setting("N8N_MCP_PROVIDERS"))
FIXTURES = json.loads(setting("N8N_MCP_FIXTURE"))

REST = "/rest"
PUBLIC = "/api/v1"
PAGE = 250
CREDENTIAL_TYPE = "httpBearerAuth"
CLIENT_PREFIX = "infinito:mcp-client:"
SCOPES = [
    "workflow:create",
    "workflow:list",
    "workflow:delete",
    "workflow:activate",
    "workflow:deactivate",
]

WEBHOOK_TYPE = "n8n-nodes-base.webhook"
WEBHOOK_VERSION = 2
WEBHOOK_NAME = "Infinito Probe Webhook"
EXECUTOR_TYPE = "@n8n/n8n-nodes-langchain.toolExecutor"
EXECUTOR_VERSION = 1
EXECUTOR_NAME = "Infinito Probe Call"
CLIENT_TYPE = "@n8n/n8n-nodes-langchain.mcpClientTool"
CLIENT_VERSION = 1
MAIN = "main"
AI_TOOL = "ai_tool"

WEBHOOK_ATTEMPTS = 10
WEBHOOK_DELAY = 3
MAX_TOOL_NAME = 64
REQUEST_TIMEOUT = 60

SESSION = {"cookie": ""}


def decoded(raw):
    """
    Args:
        raw: response bytes.

    Returns:
        The decoded JSON, or None for an empty body.
    """
    return json.loads(raw) if raw else None


def call(path, method, payload, api_key):
    """
    Args:
        path: API path below the n8n origin.
        method: HTTP method.
        payload: JSON-serialisable request body, or None.
        api_key: public-API key, or None to ride the owner cookie.

    Returns:
        ``(status, body)`` with the decoded body.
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
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:  # noqa: S310 - fixed http:// base from N8N_BASE
            for header in response.headers.get_all("Set-Cookie") or []:
                if header.startswith("n8n-auth="):
                    SESSION["cookie"] = header.split(";", 1)[0]
            return response.status, decoded(response.read())
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")


def unwrapped(body):
    """
    Args:
        body: a decoded API answer.

    Returns:
        Its ``data`` member when it has one, else the answer itself.
    """
    if isinstance(body, dict) and "data" in body:
        return body["data"]
    return body


def records(body, what):
    """
    Args:
        body: ``{"data": [...]}``, a bare list, or ``{"data": {"items": [...]}}``.
        what: noun naming the collection, for the failure message.

    Returns:
        The list of record mappings.
    """
    listed = unwrapped(body)
    if isinstance(listed, dict) and "items" in listed:
        listed = listed["items"]
    if listed is None:
        return []
    if not isinstance(listed, list) or not all(isinstance(i, dict) for i in listed):
        sys.exit(f"FAILED listing {what}: expected records")
    return listed


def login():
    status, body = call(
        f"{REST}/login",
        "POST",
        {"emailOrLdapLoginId": EMAIL, "password": PASSWORD},
        None,
    )
    if status != 200:
        sys.exit(f"FAILED logging in as the n8n owner: {status} {body}")


def api_key():
    """
    Returns:
        ``(secret, id)`` of a public-API key minted for this run; a leftover
        of a dead run is deleted first.
    """
    params = urllib.parse.urlencode({"label": KEY_NAME, "take": PAGE, "skip": 0})
    status, body = call(f"{REST}/api-keys?{params}", "GET", None, None)
    if status != 200:
        sys.exit(f"FAILED listing api keys: {status} {body}")
    for key in records(body, "api keys"):
        if key.get("label") == KEY_NAME:
            call(f"{REST}/api-keys/{key['id']}", "DELETE", None, None)
    status, body = call(
        f"{REST}/api-keys",
        "POST",
        {"label": KEY_NAME, "scopes": SCOPES, "expiresAt": None},
        None,
    )
    if status not in (200, 201):
        sys.exit(f"FAILED creating api key {KEY_NAME}: {status} {body}")
    created = unwrapped(body)
    return str(created["rawApiKey"]), str(created["id"])


def revoke_key(key_id):
    """
    Args:
        key_id: id of the key this run minted.
    """
    status, body = call(f"{REST}/api-keys/{key_id}", "DELETE", None, None)
    if status != 200:
        sys.exit(f"FAILED revoking api key {KEY_NAME}: {status} {body}")


def read_only_tools(provider):
    """
    Args:
        provider: one discovered provider.

    Returns:
        The tools it serves that are not declared mutating.
    """
    return set(provider["tools"]) - set(provider.get("mutating") or [])


def pick(fixtures, providers):
    """
    Args:
        fixtures: ``{id, tool, args, expect}`` candidates, in priority order.
        providers: discovered providers.

    Returns:
        ``(fixture, provider)`` of the first fixture a provider serves
        read-only, or None when no candidate qualifies.
    """
    for fixture in fixtures:
        for provider in providers:
            if provider["id"] == fixture["id"] and fixture["tool"] in read_only_tools(
                provider
            ):
                return fixture, provider
    return None


def node_name(provider_id):
    """
    Args:
        provider_id: the provider's application_id.

    Returns:
        The MCP Client Tool node name the managed agent workflow uses as well.
    """
    return "mcp_" + re.sub(r"[^a-zA-Z0-9]+", "_", provider_id).strip("_")


def served_tool_name(node, tool):
    """
    Args:
        node: name of the MCP Client Tool node.
        tool: the tool's name on the provider.

    Returns:
        ``buildMcpToolName`` of n8n@3.7.4: the node name with every
        non-alphanumeric character as ``_``, prefixed to the tool name, losing
        prefix characters first past 64 characters.
    """
    prefix = re.sub(r"[^a-zA-Z0-9]", "_", node)
    full = f"{prefix}_{tool}"
    if len(full) <= MAX_TOOL_NAME:
        return full
    room = MAX_TOOL_NAME - len(tool) - 1
    return f"{prefix[:room]}_{tool}" if room > 0 else tool


def bearer_reference(provider):
    """
    Args:
        provider: the chosen provider.

    Returns:
        The ``{"id", "name"}`` reference to the managed bearer credential the
        agent workflow created for it.
    """
    name = f"{CLIENT_PREFIX}{provider['id']}"
    status, body = call(f"{REST}/credentials", "GET", None, None)
    if status != 200:
        sys.exit(f"FAILED listing credentials: {status} {body}")
    matches = [c for c in records(body, "credentials") if c.get("name") == name]
    if len(matches) != 1:
        sys.exit(f"FAILED: {len(matches)} credentials named {name}, expected 1")
    return {"id": str(matches[0]["id"]), "name": name}


def client_node(provider, fixture, reference):
    """
    Args:
        provider: the chosen provider carrying ``id`` and ``url``.
        fixture: the chosen candidate.
        reference: ``{"id", "name"}`` reference to the provider's bearer.

    Returns:
        The MCP Client Tool node, pinned to the fixture tool.
    """
    name = node_name(provider["id"])
    return {
        "id": name,
        "name": name,
        "type": CLIENT_TYPE,
        "typeVersion": CLIENT_VERSION,
        "position": [220, 220],
        "parameters": {
            "sseEndpoint": provider["url"],
            "authentication": "bearerAuth",
            "include": "selected",
            "includeTools": [fixture["tool"]],
        },
        "credentials": {CREDENTIAL_TYPE: reference},
    }


def workflow_body(provider, fixture, reference, path):
    """
    Args:
        provider: the chosen provider.
        fixture: the chosen candidate.
        reference: ``{"id", "name"}`` reference to the provider's bearer.
        path: unguessable webhook path of this run.

    Returns:
        The probe workflow as the public API accepts it.
    """
    node = client_node(provider, fixture, reference)
    served = served_tool_name(node["name"], fixture["tool"])
    webhook = {
        "id": "infinito-probe-webhook",
        "name": WEBHOOK_NAME,
        "type": WEBHOOK_TYPE,
        "typeVersion": WEBHOOK_VERSION,
        "position": [0, 0],
        "webhookId": path,
        "parameters": {
            "httpMethod": "POST",
            "path": path,
            "responseMode": "lastNode",
            "options": {},
        },
    }
    executor = {
        "id": "infinito-probe-call",
        "name": EXECUTOR_NAME,
        "type": EXECUTOR_TYPE,
        "typeVersion": EXECUTOR_VERSION,
        "position": [220, 0],
        "parameters": {
            "toolName": served,
            "query": json.dumps({served: fixture["args"]}),
        },
    }
    return {
        "name": PROBE_NAME,
        "settings": {"executionOrder": "v1"},
        "nodes": [webhook, executor, node],
        "connections": {
            WEBHOOK_NAME: {MAIN: [[{"node": EXECUTOR_NAME, "type": MAIN, "index": 0}]]},
            node["name"]: {
                AI_TOOL: [[{"node": EXECUTOR_NAME, "type": AI_TOOL, "index": 0}]]
            },
        },
    }


def delete_workflow(key, flow_id):
    """
    Args:
        key: the public-API key.
        flow_id: id of the workflow to deactivate and delete.
    """
    call(f"{PUBLIC}/workflows/{flow_id}/deactivate", "POST", None, key)
    call(f"{PUBLIC}/workflows/{flow_id}", "DELETE", None, key)


def delete_leftovers(key):
    """
    Args:
        key: the public-API key used to delete probe workflows of dead runs.
    """
    params = urllib.parse.urlencode({"name": PROBE_NAME, "limit": PAGE})
    status, body = call(f"{PUBLIC}/workflows?{params}", "GET", None, key)
    if status != 200:
        sys.exit(f"FAILED listing workflows: {status} {body}")
    for flow in records(body, "workflows"):
        if flow.get("name") == PROBE_NAME:
            delete_workflow(key, flow["id"])


def post_webhook(path):
    """
    Args:
        path: webhook path of this run.

    Returns:
        The decoded answer; only a 404 is retried while n8n registers the route.
    """
    for _ in range(WEBHOOK_ATTEMPTS):
        status, body = call(f"/webhook/{path}", "POST", {}, None)
        if status == 200:
            return body
        if status != 404:
            sys.exit(f"FAILED calling the probe webhook: {status} {body}")
        time.sleep(WEBHOOK_DELAY)
    sys.exit(
        f"FAILED calling the probe webhook: still 404 after {WEBHOOK_ATTEMPTS} attempts"
    )


def run_probe(key, body, path):
    """
    Args:
        key: the public-API key.
        body: the rendered workflow.
        path: its webhook path.

    Returns:
        The webhook answer; the workflow is removed again either way.
    """
    status, created = call(f"{PUBLIC}/workflows", "POST", body, key)
    if status not in (200, 201) or not isinstance(created, dict) or "id" not in created:
        sys.exit(f"FAILED creating {PROBE_NAME}: {status} {created}")
    flow_id = created["id"]
    try:
        status, detail = call(
            f"{PUBLIC}/workflows/{flow_id}/activate", "POST", None, key
        )
        if status != 200:
            sys.exit(f"FAILED activating {PROBE_NAME}: {status} {detail}")
        return post_webhook(path)
    finally:
        delete_workflow(key, flow_id)


def verify(answer, fixture, provider):
    """
    Args:
        answer: the webhook answer.
        fixture: the chosen candidate.
        provider: the chosen provider.

    Raises:
        SystemExit: when the tool result lacks the expected content.
    """
    item = answer[0] if isinstance(answer, list) and answer else answer
    if fixture["expect"] not in json.dumps(item):
        sys.exit(
            f"FAILED: {fixture['tool']} on {provider['id']} did not return "
            f"{fixture['expect']!r}"
        )


def main():
    chosen = pick(FIXTURES, PROVIDERS)
    if chosen is None:
        print("SKIPPED")
        return
    fixture, provider = chosen
    login()
    key, key_id = api_key()
    try:
        delete_leftovers(key)
        path = "infinito-probe-" + os.urandom(16).hex()
        body = workflow_body(provider, fixture, bearer_reference(provider), path)
        verify(run_probe(key, body, path), fixture, provider)
    finally:
        revoke_key(key_id)
    print(f"OK {provider['id']}")


if __name__ == "__main__":
    main()
