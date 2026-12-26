# covers: roles/web-app-nod/tasks/utils/gateway.yml
"""Runs the gateway step of the deploy against a stand-in of the Nod API."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

STEP = PROJECT_ROOT / "roles/web-app-nod/tasks/utils/gateway.yml"
HOST = "nod.example.test"
TOKEN = "n" * 48
REASON = "Model discovery failed: the gateway hung up."
LOST = {
    "id": "lost",
    "provider": "compatible",
    "managed": True,
    "status": "reconnect",
    "issue": {"reason": REASON},
}
KEPT = {"id": "kept", "provider": "openai", "managed": True, "status": "connected"}
OWN = {"id": "own", "provider": "mistral", "managed": False, "status": "reconnect"}


class _Nod(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _admitted(self) -> bool:
        return (
            self.headers["Host"] == HOST
            and self.headers["Authorization"] == f"Bearer {TOKEN}"
        )

    def do_GET(self) -> None:
        if self.path != "/api/models" or not self._admitted():
            return self._reply(401, {})
        return self._reply(200, {"connections": self.server.connections})

    def do_POST(self) -> None:
        if not self._admitted():
            return self._reply(401, {})
        self.server.posts.append(self.path)
        return self._reply(400 if len(self.server.posts) == 1 else 200, {})

    def log_message(self, *args) -> None:
        """Keep the test output free of access lines."""


class TestGateway(unittest.TestCase):
    def deploy(self, *connections: dict) -> tuple[list[str], str]:
        """Run the step once.

        Args:
            connections: what Nod lists.

        Returns:
            the paths the step posted to and the log of the play.
        """
        nod = ThreadingHTTPServer(("127.0.0.1", 0), _Nod)
        nod.connections, nod.posts = list(connections), []
        threading.Thread(target=nod.serve_forever, daemon=True).start()
        self.addCleanup(nod.server_close)
        self.addCleanup(nod.shutdown)
        play = {
            "hosts": "localhost",
            "gather_facts": False,
            "vars": {
                "NOD_API_URL": f"http://127.0.0.1:{nod.server_port}",
                "NOD_API_HEADERS": {"Host": HOST, "Authorization": f"Bearer {TOKEN}"},
            },
            "tasks": [{"ansible.builtin.include_tasks": str(STEP)}],
        }
        with tempfile.TemporaryDirectory() as workdir:
            playbook = Path(workdir) / "play.yml"
            playbook.write_text(json.dumps([play]), encoding="utf-8")
            result = subprocess.run(
                ["ansible-playbook", "-i", "localhost,", "-c", "local", str(playbook)],
                cwd=PROJECT_ROOT,
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_LOCAL_TEMP": workdir,
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return nod.posts, result.stdout

    def test_a_lost_gateway_connection_is_loaded_until_nod_has_it(self) -> None:
        posts, log = self.deploy(KEPT, LOST, OWN)
        self.assertEqual(posts, ["/api/models/connections/lost/refresh"] * 2)
        self.assertIn(REASON, log)

    def test_a_connected_gateway_is_left_alone(self) -> None:
        self.assertEqual(self.deploy(KEPT, OWN)[0], [])


if __name__ == "__main__":
    unittest.main()
