from __future__ import annotations

import base64
import io
import json
import runpy
import types
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest.mock import patch

from . import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/web-app-wazuh/files/python/rbac_passwords.py"
INVENTORY = {"wazuh": "new-api-1A", "wazuh-internal-client": "new-wui-1A"}


class FakeManager:
    def __init__(self, stored: dict[str, str], ids: dict[str, int], accepts: bool):
        self.stored = stored
        self.ids = ids
        self.accepts = accepts
        self.applies = True
        self.revocations_fail = 0
        self.updates: list[tuple[int, str]] = []
        self.revoked: list[set[int]] = []
        self.events: list[str] = []

    def urlopen(self, request, context=None):
        username, password = (
            base64.b64decode(request.get_header("Authorization").removeprefix("Basic "))
            .decode()
            .split(":", 1)
        )
        if self.stored.get(username) != password:
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", None, io.BytesIO(b"{}")
            )
        return io.BytesIO(json.dumps({"data": {"token": "jwt"}}).encode())

    def orm(self) -> types.ModuleType:
        manager = self

        class Session:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class AuthenticationManager(Session):
            def get_user(self, username):
                return (
                    {"id": manager.ids[username], "username": username}
                    if username in manager.ids
                    else False
                )

            def update_user(self, user_id, password):
                if not manager.accepts:
                    return False
                manager.updates.append((user_id, password))
                manager.events.append("update")
                if manager.applies:
                    name = next(n for n, i in manager.ids.items() if i == user_id)
                    manager.stored[name] = password
                return True

        class TokenManager(Session):
            def add_user_roles_rules(self, users):
                if manager.revocations_fail:
                    manager.revocations_fail -= 1
                    raise RuntimeError("blacklist write failed")
                manager.revoked.append(users)
                manager.events.append("revoke")

        module = types.ModuleType("wazuh.rbac.orm")
        module.AuthenticationManager = AuthenticationManager
        module.TokenManager = TokenManager
        return module


def _run(manager: FakeManager) -> str:
    out = io.StringIO()
    env = {
        "WAZUH_API_CA": "/etc/wazuh-manager/certs/root-ca.pem",
        "WAZUH_API_USERS": json.dumps(INVENTORY),
    }
    with (
        patch("urllib.request.urlopen", manager.urlopen),
        patch("ssl.create_default_context"),
        patch.dict("os.environ", env),
        patch.dict(
            "sys.modules",
            {
                "wazuh": types.ModuleType("wazuh"),
                "wazuh.rbac": types.ModuleType("wazuh.rbac"),
                "wazuh.rbac.orm": manager.orm(),
            },
        ),
        redirect_stdout(out),
    ):
        runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
    return out.getvalue().strip()


class TestApiPasswords(unittest.TestCase):
    def test_users_in_sync_report_ok_without_writing(self):
        manager = FakeManager(
            dict(INVENTORY), {"wazuh": 1, "wazuh-internal-client": 2}, True
        )
        self.assertEqual(_run(manager), "OK")
        self.assertEqual(manager.updates, [])
        self.assertEqual(manager.revoked, [])

    def test_a_rotated_user_gets_the_inventory_password_and_loses_its_tokens(self):
        manager = FakeManager(
            {"wazuh": INVENTORY["wazuh"], "wazuh-internal-client": "old"},
            {"wazuh": 1, "wazuh-internal-client": 7},
            True,
        )
        self.assertEqual(_run(manager), "CHANGED")
        self.assertEqual(manager.updates, [(7, INVENTORY["wazuh-internal-client"])])
        self.assertEqual(manager.revoked, [{7}, {7}])
        self.assertEqual(manager.stored, INVENTORY)

    def test_tokens_minted_with_the_old_password_are_revoked_after_the_update(self):
        manager = FakeManager(
            {"wazuh": INVENTORY["wazuh"], "wazuh-internal-client": "old"},
            {"wazuh": 1, "wazuh-internal-client": 7},
            True,
        )
        _run(manager)
        self.assertEqual(manager.events, ["revoke", "update", "revoke"])

    def test_both_rotated_users_are_reconciled(self):
        manager = FakeManager(
            {"wazuh": "old", "wazuh-internal-client": "old"},
            {"wazuh": 1, "wazuh-internal-client": 2},
            True,
        )
        self.assertEqual(_run(manager), "CHANGED")
        self.assertEqual(
            sorted(manager.updates),
            [(1, INVENTORY["wazuh"]), (2, INVENTORY["wazuh-internal-client"])],
        )

    def test_a_missing_user_is_an_error(self):
        manager = FakeManager({"wazuh": INVENTORY["wazuh"]}, {"wazuh": 1}, True)
        with self.assertRaises(RuntimeError) as raised:
            _run(manager)
        self.assertIn("wazuh-internal-client", str(raised.exception))

    def test_a_refused_update_is_an_error(self):
        manager = FakeManager(
            {
                "wazuh": "old",
                "wazuh-internal-client": INVENTORY["wazuh-internal-client"],
            },
            {"wazuh": 1, "wazuh-internal-client": 2},
            False,
        )
        with self.assertRaises(RuntimeError):
            _run(manager)
        self.assertEqual(manager.stored["wazuh"], "old")

    def test_a_failed_revocation_is_repeated_by_the_retry(self):
        manager = FakeManager(
            {
                "wazuh": "old",
                "wazuh-internal-client": INVENTORY["wazuh-internal-client"],
            },
            {"wazuh": 1, "wazuh-internal-client": 2},
            True,
        )
        manager.revocations_fail = 1
        with self.assertRaises(RuntimeError):
            _run(manager)
        self.assertEqual(manager.revoked, [])
        self.assertEqual(_run(manager), "CHANGED")
        self.assertEqual(manager.revoked, [{1}, {1}])
        self.assertEqual(manager.stored, INVENTORY)

    def test_a_password_the_api_still_refuses_exits_non_zero(self):
        manager = FakeManager(
            {
                "wazuh": "old",
                "wazuh-internal-client": INVENTORY["wazuh-internal-client"],
            },
            {"wazuh": 1, "wazuh-internal-client": 2},
            True,
        )
        manager.applies = False
        with self.assertRaises(SystemExit) as raised:
            _run(manager)
        self.assertIn("wazuh", str(raised.exception.code))
        self.assertEqual(manager.updates, [(1, INVENTORY["wazuh"])])

    def test_a_non_401_answer_is_raised_with_its_status(self):
        def refuse(request, context=None):
            raise urllib.error.HTTPError(
                request.full_url, 500, "Internal", None, io.BytesIO(b"not ready")
            )

        manager = FakeManager(dict(INVENTORY), {"wazuh": 1}, True)
        manager.urlopen = refuse
        with self.assertRaises(RuntimeError) as raised:
            _run(manager)
        self.assertIn("HTTP 500", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
