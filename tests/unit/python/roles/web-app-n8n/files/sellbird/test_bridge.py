from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import json
import unittest

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-n8n/files/python/sellbird/bridge.py"
NOW = 1_800_000_000
SECRETS = {"alice": "a" * 64, "bob": "b" * 64}
CONFIG = {
    "crm": "espocrm",
    "rate_limit": 2,
    "users": {
        "alice": {"secret": SECRETS["alice"], "crm_user": "u-alice"},
        "bob": {"secret": SECRETS["bob"], "crm_user": "u-bob"},
    },
}


def _load():
    spec = importlib.util.spec_from_file_location("sellbird_bridge", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


bridge = _load()


def signed(event, secret, delivery="d-1", at=NOW):
    """
    Args:
        event: Sellbird event to deliver.
        secret: HMAC secret that signs it.
        delivery: Sellbird-Delivery id.
        at: signature timestamp.

    Returns:
        The request the Verify node receives.
    """
    body = json.dumps(event).encode()
    digest = hmac.new(
        secret.encode(), f"{at}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return {
        "headers": {
            "Sellbird-Signature": f"t={at},v1={digest}",
            "Sellbird-Delivery": delivery,
        },
        "body_b64": base64.b64encode(body).decode(),
        "now": NOW,
    }


def event(kind, **data):
    return {
        "type": kind,
        "data": {
            "person": {"id": "p1", "name": "Ada Lovelace", "email": "ada@example.org"},
            **data,
        },
    }


class TestSignature(unittest.TestCase):
    def test_a_valid_signature_names_the_signing_user(self) -> None:
        state: dict = {}
        decision = bridge.verify(
            signed(event("lead.created"), SECRETS["bob"]), CONFIG, state
        )
        self.assertEqual(decision["status"], 202)
        self.assertEqual(decision["user"], "bob")
        self.assertEqual(decision["request"]["body"]["assignedUserId"], "u-bob")

    def test_a_wrong_secret_answers_401_and_plans_no_write(self) -> None:
        decision = bridge.verify(signed(event("lead.created"), "x" * 64), CONFIG, {})
        self.assertEqual(decision, {"status": 401, "reason": "signature"})

    def test_a_missing_signature_answers_401(self) -> None:
        request = signed(event("lead.created"), SECRETS["alice"])
        del request["headers"]["Sellbird-Signature"]
        self.assertEqual(bridge.verify(request, CONFIG, {})["status"], 401)

    def test_a_tampered_body_answers_401(self) -> None:
        request = signed(event("lead.created"), SECRETS["alice"])
        request["body_b64"] = base64.b64encode(b'{"type": "lead.created"}').decode()
        self.assertEqual(bridge.verify(request, CONFIG, {})["status"], 401)

    def test_a_signature_outside_the_replay_window_answers_401(self) -> None:
        for offset in (-301, 301):
            with self.subTest(offset=offset):
                request = signed(
                    event("lead.created"), SECRETS["alice"], at=NOW + offset
                )
                self.assertEqual(bridge.verify(request, CONFIG, {})["status"], 401)

    def test_a_signature_at_the_window_edge_passes(self) -> None:
        request = signed(event("lead.created"), SECRETS["alice"], at=NOW - 300)
        self.assertEqual(bridge.verify(request, CONFIG, {})["status"], 202)


class TestDedupAndRate(unittest.TestCase):
    def test_a_repeated_delivery_answers_200_without_a_second_write(self) -> None:
        state: dict = {}
        first = bridge.verify(
            signed(event("lead.created"), SECRETS["alice"]), CONFIG, state
        )
        again = bridge.verify(
            signed(event("lead.created"), SECRETS["alice"]), CONFIG, state
        )
        self.assertEqual(first["status"], 202)
        self.assertEqual(again, {"status": 200, "reason": "duplicate"})

    def test_more_events_than_the_limit_per_minute_answer_429(self) -> None:
        state: dict = {}
        statuses = [
            bridge.verify(
                signed(
                    event("reply.received", text="hi"),
                    SECRETS["alice"],
                    delivery=f"d-{n}",
                ),
                CONFIG,
                state,
            )["status"]
            for n in range(3)
        ]
        self.assertEqual(statuses, [202, 202, 429])

    def test_the_rate_limit_is_per_user(self) -> None:
        state: dict = {}
        for n in range(2):
            bridge.verify(
                signed(event("reply.received"), SECRETS["alice"], delivery=f"a-{n}"),
                CONFIG,
                state,
            )
        decision = bridge.verify(
            signed(event("reply.received"), SECRETS["bob"], delivery="b-0"),
            CONFIG,
            state,
        )
        self.assertEqual(decision["status"], 202)

    def test_an_unknown_event_type_is_ignored(self) -> None:
        decision = bridge.verify(
            signed({"type": "lead.deleted"}, SECRETS["alice"]), CONFIG, {}
        )
        self.assertEqual(decision, {"status": 200, "reason": "ignored"})


class TestMapping(unittest.TestCase):
    def _plan(self, crm, kind, lead_id=None, **data):
        return bridge.plan_request(crm, event(kind, **data), "u-1", lead_id)

    def test_each_event_maps_to_its_espocrm_entity(self) -> None:
        expected = {
            "lead.created": ("POST", "/api/v1/Lead"),
            "reply.received": ("POST", "/api/v1/Note"),
            "meeting.booked": ("POST", "/api/v1/Meeting"),
        }
        for kind, (method, path) in expected.items():
            with self.subTest(kind=kind):
                plan = self._plan("espocrm", kind)
                self.assertEqual((plan["method"], plan["path"]), (method, path))
                self.assertIn(bridge.SOURCE_TAG, json.dumps(plan["body"]))
                self.assertEqual(plan["body"]["assignedUserId"], "u-1")

    def test_a_stage_change_updates_the_known_lead_status(self) -> None:
        plan = self._plan("espocrm", "stage.changed", lead_id="L1", to="won")
        self.assertEqual(
            plan,
            {
                "method": "PUT",
                "path": "/api/v1/Lead/L1",
                "body": {"status": "Converted"},
            },
        )

    def test_each_event_maps_to_its_suitecrm_module(self) -> None:
        expected = {
            "lead.created": "Leads",
            "reply.received": "Notes",
            "meeting.booked": "Meetings",
        }
        for kind, module in expected.items():
            with self.subTest(kind=kind):
                body = self._plan("suitecrm", kind)["body"]["data"]
                self.assertEqual(body["type"], module)
                self.assertIn(bridge.SOURCE_TAG, body["attributes"]["description"])
                self.assertEqual(body["attributes"]["assigned_user_id"], "u-1")

    def test_a_suitecrm_stage_change_patches_the_lead(self) -> None:
        plan = self._plan("suitecrm", "stage.changed", lead_id="L1", to="lost")
        self.assertEqual(plan["method"], "PATCH")
        self.assertEqual(
            plan["body"]["data"],
            {"type": "Leads", "id": "L1", "attributes": {"status": "Dead"}},
        )

    def test_verify_items_returns_the_decision_with_its_state(self) -> None:
        request = signed(event("lead.created"), SECRETS["alice"])
        out = bridge.verify_items([{"json": {**request, "state": {}}}], CONFIG)
        self.assertEqual(out[0]["json"]["status"], 202)
        self.assertIn("d-1", out[0]["json"]["state"]["deliveries"])


if __name__ == "__main__":
    unittest.main()
