# covers: plugins/lookup/http_request_program.py roles/sys-svc-compose/files/javascript/http_request.js roles/sys-svc-compose/tasks/utils/** roles/sys-svc-container/files/** roles/web-app-bluesky/tasks/04_native_admin.yml tests/integration/ansible/playbooks/_lab.py roles/sys-svc-compose/tests/integration/python/fixtures/pod_kubectl.sh roles/sys-svc-container/tests/integration/python/files/**
from __future__ import annotations

import base64
import importlib
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tests.integration.ansible.playbooks._lab import PLAYBOOK, run
from utils.cache.files import PROJECT_ROOT

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

TASKS = PROJECT_ROOT / "roles/web-app-bluesky/tasks/04_native_admin.yml"
KUBECTL = (
    PROJECT_ROOT
    / "roles/sys-svc-compose/tests/integration/python/fixtures/pod_kubectl.sh"
)
PASSWORD = "a pass'word \"ü"
RESERVED = "admin.example.app"
HANDLE = f"i8-{RESERVED}"


class _Pds(BaseHTTPRequestHandler):
    def _answer(self, status: int, **content: str) -> None:
        body = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        asked = urlparse(self.path)
        if asked.path == "/xrpc/_health":
            self._answer(200, version="1")
            return
        handle = parse_qs(asked.query)["handle"][0]
        self._answer(200, did=f"did:plc:{handle}")

    def do_POST(self) -> None:
        given = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        accounts = self.server.accounts
        if self.path == "/xrpc/com.atproto.admin.updateAccountPassword":
            admin = base64.b64encode(f"admin:{PASSWORD}".encode()).decode()
            if self.headers["Authorization"] != f"Basic {admin}":
                self._answer(401, message="Authentication Required")
                return
            accounts[given["did"].removeprefix("did:plc:")] = given["password"]
            self._answer(200)
        elif given["handle"] == RESERVED:
            self._answer(400, message="Reserved handle")
        elif given["handle"] in accounts:
            self._answer(400, message=f"Handle already taken: {given['handle']}")
        else:
            accounts[given["handle"]] = given["password"]
            self._answer(200, did=f"did:plc:{given['handle']}")

    def log_message(self, *_args) -> None:
        pass


@unittest.skipUnless(
    shutil.which("node") and PLAYBOOK.is_file(), "node and ansible are required"
)
class TestNativeAdminInThePod(unittest.TestCase):
    def accounts_after_a_deploy(self, accounts: dict[str, str]) -> dict[str, str]:
        """
        Args:
            accounts: the password by handle the PDS starts with.

        Returns:
            The same after the tasks of the role ran against its pod.
        """
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Pds)
        server.accounts = dict(accounts)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            answers, tools = root / "answers", root / "bin"
            (answers / "deployment").mkdir(parents=True)
            tools.mkdir()
            (answers / "deployment/pds.json").write_text(json.dumps(_pods.deployment()))
            pods = {"items": [_pods.pod("pds-a")]}
            (answers / "pods.json").write_text(json.dumps(pods))
            _installed.install(tools)
            (tools / "kubectl").symlink_to(KUBECTL)
            (root / "play").mkdir()
            (root / "play/roles").symlink_to(PROJECT_ROOT / "roles")
            play = {
                "hosts": "stack",
                "gather_facts": False,
                "vars": {
                    "application_id": "web-app-bluesky",
                    "STACK_HOST": "one",
                    "IS_KUBERNETES_MODE": True,
                    "IS_SWARM_MODE": False,
                    "MASK_CREDENTIALS_IN_LOGS": False,
                    "ansible_become": False,
                    "BLUESKY_PDS_CONTAINER_ADDRESS": "web-app-bluesky/pds",
                    "BLUESKY_PDS_INTERNAL_URL": f"http://127.0.0.1:{server.server_address[1]}",
                    "BLUESKY_ADMIN_HANDLE": RESERVED,
                    "BLUESKY_ADMIN_HANDLE_RESERVED": HANDLE,
                    "BLUESKY_ADMIN_EMAIL": "admin@example.app",
                    "BLUESKY_ADMIN_PASSWORD": PASSWORD,
                },
                "tasks": [{"ansible.builtin.include_tasks": str(TASKS)}],
            }
            code, output = run(
                root / "play",
                [play],
                {"stack": ["one"]},
                {
                    "KUBECTL_ANSWERS": str(answers),
                    "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                },
            )
        self.assertEqual(0, code, output)
        return server.accounts

    def test_a_new_pds_gets_its_administrator(self) -> None:
        self.assertEqual({HANDLE: PASSWORD}, self.accounts_after_a_deploy({}))

    def test_an_administrator_that_exists_gets_the_password(self) -> None:
        self.assertEqual(
            {HANDLE: PASSWORD}, self.accounts_after_a_deploy({HANDLE: "an old one"})
        )


if __name__ == "__main__":
    unittest.main()
