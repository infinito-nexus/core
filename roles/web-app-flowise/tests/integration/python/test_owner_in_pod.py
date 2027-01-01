# covers: roles/web-app-flowise/** roles/sys-svc-compose/tasks/utils/** roles/sys-svc-compose/files/python/http_request.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-compose/tests/integration/python/** roles/sys-svc-container/tests/integration/python/files/** plugins/lookup/** utils/**
from __future__ import annotations

import importlib
import secrets
import unittest
from pathlib import Path
from typing import Any

_pod_play = importlib.import_module(
    "roles.sys-svc-compose.tests.integration.python._pod_play"
)

ROLE = "web-app-flowise"
BOT = {
    "username": "bot",
    "email": "bot@example.test",
    "password": secrets.token_urlsafe(16),
}


class _Flowise(_pod_play.Application):
    def answer(self, path: str, body: Any) -> tuple[int, Any]:
        if path != "/api/v1/account/register":
            return 404, {}
        if any(status == 201 for _, _, status in self.calls):
            return 400, {"message": "You can only have one organization"}
        return 201, {"user": body["user"]["email"]}


@unittest.skipUnless(_pod_play.PLAYBOOK.is_file(), "ansible-playbook is required")
class TestOwnerInPod(unittest.TestCase):
    def test_the_owner_is_registered_once_from_inside_the_pod(self) -> None:
        port = _pod_play.serve(self, _Flowise)
        done = _pod_play.run(
            self,
            ROLE,
            "flowise",
            ("utils/owner.yml", "utils/owner.yml"),
            {
                "FLOWISE_PORT_INTERNAL": port,
                "users": {"flowise-api-bot": BOT},
                "applications": {ROLE: {}},
            },
            {"node": Path(__file__).parent / "fixtures" / "node.sh"},
        )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual([201, 400], [status for _, _, status in _Flowise.calls])
        self.assertEqual(
            {"email": BOT["email"], "name": "bot", "credential": BOT["password"]},
            _Flowise.calls[0][1]["user"],
        )


if __name__ == "__main__":
    unittest.main()
