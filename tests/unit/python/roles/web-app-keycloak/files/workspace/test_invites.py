from __future__ import annotations

import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from tests.utils.openbao_stub import OpenBaoStub

from . import PROJECT_ROOT

sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python"))
sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python/workspace"))

import invites as m
from workspaces import INVITE_PREFIX, PENDING_PREFIX

WS = "0f1e2d3c-4b5a-4968-8776-655443322110"
KEY = "77777777-7777-4777-8777-777777777777"
KEY2 = "88888888-8888-4888-8888-888888888888"
SECRET = "f" * 64
INVITEE = "newcomer@example.com"


class StagedCase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        token = scratch / "token"
        token.write_text(SECRET, encoding="utf-8")
        self.env = {
            "BAO_ADDR": "https://openbao.example.com",
            "BAO_TOKEN_FILE": str(token),
        }


class TestStaged(StagedCase):
    def setUp(self) -> None:
        super().setUp()
        self.stub = OpenBaoStub(tokens={SECRET: ["platform/store/invites/"]}, logins={})
        self.addCleanup(self.stub.close)
        self.stub.put(
            f"platform/store/invites/{WS}/{KEY}",
            {"email": " NewComer@Example.com", "role": "Admin"},
        )
        self.env = {
            **self.env,
            "BAO_ADDR": self.stub.addr,
            "BAO_CACERT": self.stub.cafile,
        }

    def test_the_staged_invitation_comes_from_the_store_path_with_the_task_token(
        self,
    ) -> None:
        self.assertEqual(m.staged(self.env, WS, KEY), (INVITEE, "Admin"))
        self.assertEqual(
            self.stub.requests[-1][1], f"platform/data/store/invites/{WS}/{KEY}"
        )

    def test_a_missing_denied_or_untrusted_read_is_a_refusal(self) -> None:
        other = Path(self.env["BAO_TOKEN_FILE"]).with_name("other-token")
        other.write_text("s.other", encoding="utf-8")
        self.stub.tokens["s.other"] = ["platform/store/other/"]
        for name, env, key in (
            ("missing", self.env, KEY2),
            ("denied", {**self.env, "BAO_TOKEN_FILE": str(other)}, KEY),
            ("untrusted", {**self.env, "BAO_CACERT": ""}, KEY),
        ):
            with self.subTest(name), self.assertRaises(ValueError) as caught:
                m.staged(env, WS, key)
            self.assertNotIn(SECRET, str(caught.exception))

    def test_plain_http_is_refused_off_a_network_without_tls(self) -> None:
        for addr in ("http://openbao.example.com", "http://openbao.onion.example.com"):
            with self.subTest(addr=addr), self.assertRaises(ValueError):
                m.staged({**self.env, "BAO_ADDR": addr}, WS, KEY)
        self.assertEqual(
            [request for request in self.stub.requests if "invites" in request[1]], []
        )


class TestPendingKeys(unittest.TestCase):
    def test_a_recorded_key_moves_to_its_new_role_and_keeps_the_others(self) -> None:
        attributes = {PENDING_PREFIX + "Viewer": [KEY2, KEY]}
        m.record_key(attributes, KEY, "Admin", INVITEE)
        self.assertEqual(
            attributes,
            {
                PENDING_PREFIX + "Viewer": [KEY2],
                PENDING_PREFIX + "Admin": [KEY],
                INVITE_PREFIX + KEY: [INVITEE],
            },
        )

    def test_dropping_the_last_key_of_a_role_removes_its_listing(self) -> None:
        attributes = {"workspace.id": [WS]}
        m.record_key(attributes, KEY, "Admin", INVITEE)
        m.drop_key(attributes, KEY)
        self.assertEqual(attributes, {"workspace.id": [WS]})


class TestWriteAttributes(unittest.TestCase):
    def test_the_organization_goes_back_whole_with_the_edit(self) -> None:
        kc = mock.Mock()
        kc.call.side_effect = [
            ({"id": "o-1", "attributes": {"workspace.id": [WS]}}, ""),
            (None, ""),
        ]
        ws = mock.Mock(base="organizations/o-1")
        m.write_attributes(
            kc, ws, lambda attributes: m.record_key(attributes, KEY, "Admin", INVITEE)
        )
        written = {
            "id": "o-1",
            "attributes": {
                "workspace.id": [WS],
                PENDING_PREFIX + "Admin": [KEY],
                INVITE_PREFIX + KEY: [INVITEE],
            },
        }
        self.assertEqual(
            kc.call.call_args_list,
            [
                mock.call("GET", "organizations/o-1"),
                mock.call("PUT", "organizations/o-1", written),
            ],
        )
        self.assertEqual(ws.org, written)


if __name__ == "__main__":
    unittest.main()
