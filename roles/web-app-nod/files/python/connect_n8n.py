"""Connect Nod to n8n through n8n's instance-level MCP server.

Asks Nod whether it already holds a connection to this n8n. When it does not,
signs in to n8n as the owner of Nod, lets n8n issue that account a fresh MCP
access token and hands the token to Nod, which checks it against n8n before it
saves it.

Prints ``CHANGED`` or ``OK``. Exits with 75 when a later try can succeed, and
with 1 when it cannot.

Environment:
    N8N_BASE:      origin of the n8n API as this host reaches it.
    N8N_EMAIL:     email of the n8n account Nod acts for.
    N8N_PASSWORD:  password of that account.
    N8N_INSTANCE:  origin of n8n as the Nod server reaches it.
    NOD_BASE:      origin of the Nod API as this host reaches it.
    NOD_HOST:      public host name Nod accepts in the Host header.
    NOD_TOKEN:     access token of Nod.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SESSION_COOKIE = "n8n-auth="
TRY_AGAIN = 75
PASSING_STATUSES = (429, 502, 503, 504)


def call(url, headers, payload=None):
    """Return ``(status, body, cookies)`` of one JSON request.

    Args:
        url: absolute URL.
        headers: extra request headers.
        payload: JSON-serialisable body, sent with POST; None sends a GET.
    """
    request = urllib.request.Request(  # noqa: S310 - fixed http:// base from the environment
        url,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
    )
    try:
        with OPENER.open(request, timeout=60) as response:
            return (
                response.status,
                json.loads(response.read()),
                response.headers.get_all("Set-Cookie") or [],
            )
    except urllib.error.HTTPError as error:
        return error.code, None, []


def expect(step, status):
    """Stop with the step and the status when a request failed.

    Args:
        step: what the request was for.
        status: HTTP status it was answered with.
    """
    if status in (200, 201):
        return
    print(f"FAILED {step}: HTTP {status}", file=sys.stderr)
    sys.exit(TRY_AGAIN if status in PASSING_STATUSES else 1)


def connected(nod, headers, instance):
    """Tell whether Nod holds a connection to this n8n and asks for no new one.

    Args:
        nod: origin of the Nod API.
        headers: headers Nod accepts.
        instance: origin of n8n as Nod reaches it.
    """
    status, apps, _ = call(f"{nod}/api/apps", headers)
    expect("listing the apps of Nod", status)
    return any(
        path["endpoint"].startswith(f"{instance}/")
        for app in apps
        if app["slug"] == "n8n" and app["status"] == "connected"
        for path in app["accessPaths"]
    )


def issue_token(n8n, email, password):
    """Return a fresh MCP access token of one n8n account.

    Args:
        n8n: origin of the n8n API.
        email: email of the account.
        password: password of the account.
    """
    status, _, cookies = call(
        f"{n8n}/rest/login", {}, {"emailOrLdapLoginId": email, "password": password}
    )
    expect("signing in to n8n", status)
    sessions = [
        cookie.split(";", 1)[0]
        for cookie in cookies
        if cookie.startswith(SESSION_COOKIE)
    ]
    if not sessions:
        print("FAILED signing in to n8n: no session cookie", file=sys.stderr)
        sys.exit(1)
    status, body, _ = call(
        f"{n8n}/rest/mcp/api-key/rotate", {"Cookie": sessions[0]}, {}
    )
    expect("issuing an MCP access token in n8n", status)
    return body["data"]["apiKey"]


def connect(nod, headers, instance, token):
    """Save an n8n connection in Nod.

    Args:
        nod: origin of the Nod API.
        headers: headers Nod accepts.
        instance: origin of n8n as Nod reaches it.
        token: MCP access token of n8n.
    """
    status, body, _ = call(f"{nod}/api/apps/n8n/connect", headers, {"returnTo": "apps"})
    expect("opening the n8n connection in Nod", status)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(body["url"]).query)
    status, _, _ = call(
        f"{nod}/api/apps/discovery/{query['connect'][0]}/instance",
        headers,
        {"instanceUrl": instance, "token": token},
    )
    expect("saving the n8n connection in Nod", status)


def main():
    env = os.environ
    nod, instance = env["NOD_BASE"], env["N8N_INSTANCE"]
    headers = {"Host": env["NOD_HOST"], "Authorization": f"Bearer {env['NOD_TOKEN']}"}
    try:
        if connected(nod, headers, instance):
            print("OK")
            return
        token = issue_token(env["N8N_BASE"], env["N8N_EMAIL"], env["N8N_PASSWORD"])
        connect(nod, headers, instance, token)
    except (OSError, json.JSONDecodeError) as error:
        print(f"FAILED no usable answer: {error}", file=sys.stderr)
        sys.exit(TRY_AGAIN)
    print("CHANGED")


if __name__ == "__main__":
    main()
