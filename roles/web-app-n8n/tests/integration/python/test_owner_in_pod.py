# covers: roles/web-app-n8n/** roles/sys-svc-compose/tasks/utils/** roles/sys-svc-compose/files/python/http_request.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-compose/tests/integration/python/** roles/sys-svc-container/tests/integration/python/files/** plugins/lookup/** utils/**
from __future__ import annotations

import importlib
import shutil
import unittest
from typing import Any

_pod_play = importlib.import_module(
    "roles.sys-svc-compose.tests.integration.python._pod_play"
)

ROLE = "web-app-n8n"
PASSWORD = "Str0ngPassw0rd"
OWNER = {
    "username": "root",
    "email": "root@example.test",
    "firstname": "A",
    "lastname": "B.C",
}


class _N8n(_pod_play.Application):
    def answer(self, path: str, body: Any) -> tuple[int, Any]:
        created = {
            (given["email"], given["password"])
            for at, given, status in self.calls
            if at == "/rest/owner/setup" and status == 200
        }
        if path == "/rest/owner/setup":
            return (400, "already setup") if created else (200, {})
        known = (body["emailOrLdapLoginId"], body["password"]) in created
        return (200, {}) if known else (401, {"message": "Wrong username or password"})


@unittest.skipUnless(_pod_play.PLAYBOOK.is_file(), "ansible-playbook is required")
@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestOwnerInPod(unittest.TestCase):
    def test_the_owner_is_set_up_once_over_the_port_of_the_pod(self) -> None:
        port = _pod_play.serve(self, _N8n)
        services = {"n8n": {"ports": {"internal": {"http": port}}}}
        secrets = {"credentials": {"owner_password": PASSWORD}}
        done = _pod_play.run(
            self,
            ROLE,
            "n8n",
            ("utils/resolve.yml", "01_bootstrap.yml", "01_bootstrap.yml"),
            {
                "users": {"platform_administrator": OWNER},
                "applications": {ROLE: {"services": services, "secrets": secrets}},
            },
            {},
        )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(
            [("/rest/login", 401), ("/rest/owner/setup", 200), ("/rest/login", 200)],
            [(path, status) for path, _, status in _N8n.calls],
        )
        self.assertEqual(OWNER["email"], _N8n.calls[1][1]["email"])


if __name__ == "__main__":
    unittest.main()
