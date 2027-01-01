# covers: roles/web-app-nod/files/python/connect_n8n.py roles/web-app-nod/tests/integration/python/**
"""Runs ``connect_n8n.py`` against stand-ins of the Nod and the n8n API."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-nod/files/python/connect_n8n.py"
HOST = "nod.example.test"
NOD_TOKEN = "n" * 48
PASSWORD = "p" * 48
MCP_TOKEN = "fresh-mcp-token"
INSTANCE = "http://n8n:5678"
SETUP = "3f0f6f2e-6b0f-4a53-9f0e-0a4f5a1b2c3d"
SESSION = "n8n-auth=owner-session"
GIVE_UP = 1
TRY_AGAIN = 75


class _Platform(BaseHTTPRequestHandler):
    """Answers for Nod below ``/api`` and for n8n below ``/rest``."""

    def _reply(self, status, body, cookie=None):
        self._send(status, json.dumps(body).encode(), cookie)

    def _send(self, status, payload, cookie=None):
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        if cookie:
            self.send_header("Set-Cookie", f"{cookie}; Path=/; HttpOnly")
        self.end_headers()
        self.wfile.write(payload)

    def _body(self):
        return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

    def _nod_admits(self):
        return (
            self.headers["Host"] == HOST
            and self.headers["Authorization"] == f"Bearer {NOD_TOKEN}"
        )

    def do_GET(self):
        if self.path == "/api/apps" and self._nod_admits():
            return self._reply(200, self.server.apps)
        return self._reply(401, {})

    def do_POST(self):
        state = self.server
        body = self._body()
        if self.path == "/rest/login" and state.starting:
            return self._send(200, b"n8n is starting up")
        if self.path == "/rest/login":
            if body != {
                "emailOrLdapLoginId": "owner@example.test",
                "password": state.password,
            }:
                return self._reply(401, {})
            return self._reply(200, {"data": {}}, state.cookie)
        if (
            self.path == "/rest/mcp/api-key/rotate"
            and self.headers["Cookie"] == SESSION
        ):
            state.rotations += 1
            return self._reply(200, {"data": {"apiKey": MCP_TOKEN}})
        if self.path == "/api/apps/n8n/connect" and self._nod_admits():
            return self._reply(200, {"url": f"/apps?connect={SETUP}"})
        if self.path == f"/api/apps/discovery/{SETUP}/instance" and self._nod_admits():
            state.saved.append(body)
            return self._reply(state.verdict, {"ok": True})
        return self._reply(401, {})

    def log_message(self, *args):
        """Keep the test output free of access lines."""


class TestConnectN8n(unittest.TestCase):
    def setUp(self) -> None:
        self.platform = ThreadingHTTPServer(("127.0.0.1", 0), _Platform)
        self.platform.apps = []
        self.platform.cookie = SESSION
        self.platform.password = PASSWORD
        self.platform.rotations = 0
        self.platform.starting = False
        self.platform.saved = []
        self.platform.verdict = 200
        threading.Thread(target=self.platform.serve_forever, daemon=True).start()
        self.addCleanup(self.platform.server_close)
        self.addCleanup(self.platform.shutdown)

    def n8n_connection(self, status: str) -> dict:
        path = {"id": "1", "kind": "mcp", "endpoint": f"{INSTANCE}/mcp-server/http"}
        return {"slug": "n8n", "status": status, "accessPaths": [path]}

    def run_script(self) -> subprocess.CompletedProcess:
        base = f"http://127.0.0.1:{self.platform.server_port}"
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            env={
                "N8N_BASE": base,
                "N8N_EMAIL": "owner@example.test",
                "N8N_INSTANCE": INSTANCE,
                "N8N_PASSWORD": PASSWORD,
                "NOD_BASE": base,
                "NOD_HOST": HOST,
                "NOD_TOKEN": NOD_TOKEN,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def test_a_fresh_nod_gets_a_token_of_the_owner(self) -> None:
        self.platform.apps = [{"slug": "gmail", "status": "connected"}]
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout), (0, "CHANGED\n"))
        self.assertEqual(
            self.platform.saved, [{"instanceUrl": INSTANCE, "token": MCP_TOKEN}]
        )

    def test_a_stored_connection_keeps_its_token(self) -> None:
        self.platform.apps = [self.n8n_connection("connected")]
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout), (0, "OK\n"))
        self.assertEqual((self.platform.rotations, self.platform.saved), (0, []))

    def test_a_connection_that_asks_for_a_new_sign_in_is_renewed(self) -> None:
        self.platform.apps = [self.n8n_connection("disconnected")]
        self.assertEqual(self.run_script().stdout, "CHANGED\n")
        self.assertEqual(len(self.platform.saved), 1)

    def test_a_refused_sign_in_stops_before_nod_changes(self) -> None:
        self.platform.password = "another"
        result = self.run_script()
        self.assertEqual(result.returncode, GIVE_UP)
        self.assertEqual((self.platform.rotations, self.platform.saved), (0, []))

    def test_a_sign_in_without_a_session_names_its_step(self) -> None:
        for cookie in (None, "another=value"):
            with self.subTest(cookie=cookie):
                self.platform.cookie = cookie
                result = self.run_script()
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (GIVE_UP, "FAILED signing in to n8n: no session cookie\n"),
                )
        self.assertEqual((self.platform.rotations, self.platform.saved), (0, []))

    def test_a_nod_that_is_not_up_yet_gets_another_try(self) -> None:
        self.platform.shutdown()
        self.platform.server_close()
        self.assertEqual(self.run_script().returncode, TRY_AGAIN)

    def test_an_n8n_that_still_starts_gets_another_try(self) -> None:
        self.platform.starting = True
        self.assertEqual(self.run_script().returncode, TRY_AGAIN)

    def test_a_token_nod_refuses_fails_without_naming_a_secret(self) -> None:
        self.platform.verdict = 422
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        for secret in (PASSWORD, NOD_TOKEN, MCP_TOKEN):
            self.assertNotIn(secret, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
