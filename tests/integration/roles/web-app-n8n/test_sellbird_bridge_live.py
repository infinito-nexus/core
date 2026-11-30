"""Live checks of the Sellbird CRM bridge against a compose deploy.

Runs only when the environment names a deployment that carries
``web-app-n8n`` with ``services.sellbird_bridge.enabled: true`` plus
``web-app-espocrm`` and ``web-app-suitecrm``, and, for the bot check,
``web-app-openwebui``.

Environment:
    N8N_BASE_URL:              public origin of n8n.
    SELLBIRD_E2E_WEBHOOK_SECRET: the sellbird_e2e_webhook_secret credential
                               of n8n, the test identity's own HMAC secret.
    SELLBIRD_E2E_CRM_USERS:    JSON of services.sellbird_bridge.e2e_crm_users.
    ESPOCRM_BASE_URL:          public origin of EspoCRM.
    ESPOCRM_ADMIN_AUTH:        ``user:password`` of an EspoCRM administrator.
    SUITECRM_BASE_URL:         public origin of SuiteCRM.
    SUITECRM_ADMIN_TOKEN:      V8 API bearer of a SuiteCRM administrator.
    N8N_MCP_TOKEN:             bearer of the managed n8n MCP server.
    OPENWEBUI_BASE_URL:        public origin of Open WebUI.
    OPENWEBUI_ADMIN_TOKEN:     API key of an Open WebUI administrator.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import ssl
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid

N8N = os.environ.get("N8N_BASE_URL", "").rstrip("/")
SECRET = os.environ.get("SELLBIRD_E2E_WEBHOOK_SECRET", "")
CRM_USERS = json.loads(os.environ.get("SELLBIRD_E2E_CRM_USERS") or "{}")
ESPOCRM = os.environ.get("ESPOCRM_BASE_URL", "").rstrip("/")
SUITECRM = os.environ.get("SUITECRM_BASE_URL", "").rstrip("/")
OPENWEBUI = os.environ.get("OPENWEBUI_BASE_URL", "").rstrip("/")
SELLBIRD_TOOLS = {
    "sellbird_list_leads",
    "sellbird_list_replies",
    "sellbird_list_meetings",
}
POLL_SECONDS = 60
CONTEXT = ssl.create_default_context()
CONTEXT.check_hostname = False
CONTEXT.verify_mode = ssl.CERT_NONE


def http(method, url, body=None, headers=None):
    """
    Args:
        method: HTTP method.
        url: absolute URL.
        body: raw request body, or None.
        headers: request headers.

    Returns:
        ``(status, decoded JSON or text)``.
    """
    request = urllib.request.Request(  # noqa: S310 - test URLs come from the operator's environment
        url, data=body, method=method, headers=headers or {}
    )
    try:
        with urllib.request.urlopen(request, timeout=60, context=CONTEXT) as response:  # noqa: S310 - test URLs come from the operator's environment
            text = response.read().decode()
            status = response.status
    except urllib.error.HTTPError as error:
        text, status = error.read().decode(errors="replace"), error.code
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def signed_post(crm, event):
    """
    Args:
        crm: ``espocrm`` or ``suitecrm``.
        event: Sellbird event, signed as the test identity.

    Returns:
        The bridge's HTTP status.
    """
    body = json.dumps(event).encode()
    now = int(time.time())
    digest = hmac.new(
        SECRET.encode(), f"{now}.".encode() + body, hashlib.sha256
    ).hexdigest()
    status, _ = http(
        "POST",
        f"{N8N}/webhook/sellbird/events/{crm}",
        body,
        {
            "Content-Type": "application/json",
            "Sellbird-Event": event["type"],
            "Sellbird-Delivery": str(uuid.uuid4()),
            "Sellbird-Signature": f"t={now},v1={digest}",
        },
    )
    return status


def events(person):
    return [
        {
            "type": "lead.created",
            "data": {"person": person, "found_via": "integration"},
        },
        {"type": "reply.received", "data": {"person": person, "text": "Interested"}},
        {
            "type": "meeting.booked",
            "data": {"person": person, "meeting": {"starts_at": "2030-01-01 10:00:00"}},
        },
        {"type": "stage.changed", "data": {"person": person, "to": "won"}},
    ]


def poll(read):
    deadline = time.time() + POLL_SECONDS
    while True:
        found = read()
        if found or time.time() > deadline:
            return found
        time.sleep(2)


@unittest.skipUnless(
    N8N and SECRET, "needs a live deploy with the Sellbird bridge enabled"
)
class TestSellbirdBridgeLive(unittest.TestCase):
    def _crm_user(self, crm):
        if not CRM_USERS.get(crm):
            self.skipTest(f"the test identity is not mapped to {crm}")
        return CRM_USERS[crm]

    def test_an_unsigned_post_is_refused(self) -> None:
        status, _ = http(
            "POST",
            f"{N8N}/webhook/sellbird/events/espocrm",
            b'{"type": "lead.created"}',
            {
                "Content-Type": "application/json",
                "Sellbird-Delivery": str(uuid.uuid4()),
            },
        )
        self.assertEqual(status, 401)

    @unittest.skipUnless(
        ESPOCRM and os.environ.get("ESPOCRM_ADMIN_AUTH"), "needs EspoCRM admin access"
    )
    def test_each_event_type_lands_in_espocrm(self) -> None:
        crm_user = self._crm_user("espocrm")
        email = f"sellbird-it-{uuid.uuid4().hex[:8]}@example.org"
        person = {
            "id": email,
            "name": "Ada Lovelace",
            "email": email,
            "company": "Analytical Engines",
        }
        for event in events(person):
            with self.subTest(event=event["type"]):
                self.assertLess(signed_post("espocrm", event), 300)
        auth = {
            "Espo-Authorization": base64.b64encode(
                os.environ["ESPOCRM_ADMIN_AUTH"].encode()
            ).decode()
        }

        def lead():
            query = urllib.parse.urlencode(
                {
                    "where[0][type]": "equals",
                    "where[0][attribute]": "emailAddress",
                    "where[0][value]": email,
                }
            )
            _, body = http("GET", f"{ESPOCRM}/api/v1/Lead?{query}", headers=auth)
            rows = body.get("list", []) if isinstance(body, dict) else []
            return rows[0] if rows and rows[0].get("status") == "Converted" else None

        found = poll(lead)
        self.assertIsNotNone(found)
        self.assertIn("source=sellbird", found["description"])
        self.assertEqual(found["assignedUserId"], crm_user)
        for entity in ("Note", "Meeting"):
            with self.subTest(entity=entity):
                query = urllib.parse.urlencode(
                    {
                        "where[0][type]": "equals",
                        "where[0][attribute]": "parentId",
                        "where[0][value]": found["id"],
                    }
                )
                _, body = http(
                    "GET", f"{ESPOCRM}/api/v1/{entity}?{query}", headers=auth
                )
                self.assertGreaterEqual(body.get("total", 0), 1)

    @unittest.skipUnless(
        SUITECRM and os.environ.get("SUITECRM_ADMIN_TOKEN"),
        "needs SuiteCRM admin access",
    )
    def test_each_event_type_lands_in_suitecrm(self) -> None:
        crm_user = self._crm_user("suitecrm")
        email = f"sellbird-it-{uuid.uuid4().hex[:8]}@example.org"
        person = {"id": email, "name": "Ada Lovelace", "email": email}
        for event in events(person):
            with self.subTest(event=event["type"]):
                self.assertLess(signed_post("suitecrm", event), 300)
        auth = {
            "Authorization": f"Bearer {os.environ['SUITECRM_ADMIN_TOKEN']}",
            "Accept": "application/vnd.api+json",
        }

        def lead():
            query = urllib.parse.urlencode({"filter[email1][eq]": email})
            _, body = http(
                "GET", f"{SUITECRM}/legacy/Api/V8/module/Leads?{query}", headers=auth
            )
            rows = body.get("data", []) if isinstance(body, dict) else []
            return (
                rows[0]
                if rows and rows[0]["attributes"].get("status") == "Converted"
                else None
            )

        found = poll(lead)
        self.assertIsNotNone(found)
        self.assertIn("source=sellbird", found["attributes"]["description"])
        self.assertEqual(found["attributes"]["assigned_user_id"], crm_user)

    @unittest.skipUnless(
        OPENWEBUI
        and os.environ.get("OPENWEBUI_ADMIN_TOKEN")
        and os.environ.get("N8N_MCP_TOKEN"),
        "needs Open WebUI and the n8n MCP bearer",
    )
    def test_open_webui_lists_the_n8n_server_with_the_sellbird_tools(self) -> None:
        _, config = http(
            "GET",
            f"{OPENWEBUI}/api/v1/configs/tool_servers",
            headers={"Authorization": f"Bearer {os.environ['OPENWEBUI_ADMIN_TOKEN']}"},
        )
        urls = [
            str(server.get("url", ""))
            for server in config.get("TOOL_SERVER_CONNECTIONS", [])
        ]
        n8n_servers = [url for url in urls if "/mcp/infinito-mcp" in url]
        self.assertTrue(n8n_servers, urls)
        request = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        ).encode()
        _, answer = http(
            "POST",
            n8n_servers[0],
            request,
            {
                "Authorization": f"Bearer {os.environ['N8N_MCP_TOKEN']}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
        text = answer if isinstance(answer, str) else json.dumps(answer)
        for tool in SELLBIRD_TOOLS:
            self.assertIn(tool, text)


if __name__ == "__main__":
    unittest.main()
