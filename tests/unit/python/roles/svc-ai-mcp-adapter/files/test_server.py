"""Unit tests for the adapter's JSON-RPC request handling."""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import sys
import unittest
from typing import ClassVar
from unittest.mock import patch

from . import PROJECT_ROOT

FILES_DIR = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python"
MODULE_PATH = FILES_DIR / "server.py"

BASE = "real"
CLIENTS = ["web-app-hermes", "web-app-openwebui"]


def derived(consumer, base=BASE):
    """Return the bearer the controller hands one consumer.

    Args:
        consumer: the client's application id.
        base: the provider's base bearer.
    """
    return hmac.new(base.encode(), consumer.encode(), hashlib.sha256).hexdigest()


CLIENT_AUTH = f"Bearer {derived('web-app-openwebui')}"

TOOLS = {
    "example_list": {"method": "GET", "path": "/api/things"},
    "example_get": {"method": "GET", "path": "/api/things/{id}"},
}

LIMITS = {
    "request_bytes": 64,
    "response_bytes": 1048576,
    "timeout_seconds": 15,
    "concurrent_requests": 4,
    "page_size": 100,
    "result_items": 5,
    "stream_seconds": 300,
}


def load(clients=CLIENTS, **overrides):
    """Import the adapter server the way the image lays it out.

    Args:
        clients: the ``ADAPTER_CLIENTS`` the sidecar is started with.
        overrides: contract keys added to or replacing the default contract.
    """
    spec = importlib.util.spec_from_file_location("adapter_server", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(FILES_DIR))
    try:
        import policy

        contract = {
            "provider": "web-app-example",
            "upstream_url": "http://example:80",
            "auth_subject": "service_account",
            "tools": TOOLS,
            "limits": LIMITS,
            "schema_sha256": policy.schema_digest(TOOLS),
            **overrides,
        }
        env = {
            "ADAPTER_CONTRACT": json.dumps(contract),
            "ADAPTER_BEARER": BASE,
            "ADAPTER_CLIENTS": json.dumps(clients),
            "ADAPTER_PORT": "8080",
        }
        with patch.dict("os.environ", env, clear=False):
            spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(FILES_DIR))
    return module


class Recorder:
    """Capture what the handler wrote, without opening a socket."""

    def __init__(self):
        self.status = None
        self.headers = {}
        self.body = b""

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        self.headers[name] = value

    def end_headers(self):
        return None


class TestNotificationHandling(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def _handle(self, request):
        handler = self.module.Handler.__new__(self.module.Handler)
        recorder = Recorder()
        handler.send_response = recorder.send_response
        handler.send_header = recorder.send_header
        handler.end_headers = recorder.end_headers
        handler.wfile = type("W", (), {"write": lambda _self, data: None})()
        handler.headers = {}
        handler.path = self.module.ENDPOINT
        payload = json.dumps(request).encode()
        handler.rfile = type("R", (), {"read": lambda _self, _n: payload})()
        handler.headers = {
            "Content-Length": str(len(payload)),
            "Authorization": CLIENT_AUTH,
        }
        handler.do_POST()
        return recorder

    def test_a_notification_is_accepted_without_a_body(self):
        recorder = self._handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertEqual(recorder.status, 202)
        self.assertEqual(recorder.headers.get("Content-Length"), "0")

    def test_an_unknown_method_with_an_id_still_errors(self):
        recorder = self._handle({"jsonrpc": "2.0", "id": 1, "method": "nope"})
        self.assertEqual(recorder.status, 400)


class FakeResponse:
    """Stands in for what the opener returns."""

    def __init__(self, body=b"{}"):
        self._body = body

    def read(self, _limit=None):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestFixedTarget(unittest.TestCase):
    """No client input may move the request off the contracted upstream."""

    def setUp(self):
        self.module = load()

    def _opened(self, tool, arguments):
        seen = {}

        def fake_open(request, timeout=None):
            seen["url"] = request.full_url
            return FakeResponse()

        spec = self.module.CONTRACT["tools"][tool]
        with patch.object(self.module.OPENER, "open", fake_open):
            self.module.call_upstream(spec["method"], spec["path"], arguments)
        return seen["url"]

    def test_the_request_stays_on_the_contracted_origin(self):
        url = self._opened("example_get", {"id": "7"})
        self.assertEqual("http://example:80/api/things/7", url)

    def test_an_argument_naming_another_host_cannot_move_the_request(self):
        url = self._opened("example_get", {"id": "http://evil.example/steal"})
        self.assertTrue(
            url.startswith("http://example:80/api/things/"),
            f"a client argument reached outside the contracted origin: {url}",
        )
        self.assertNotIn("evil.example/steal", url)

    def test_a_path_argument_cannot_escape_its_segment(self):
        url = self._opened("example_get", {"id": "../../admin"})
        self.assertEqual("http://example:80/api/things/..%2F..%2Fadmin", url)

    def test_an_uncontracted_argument_lands_in_the_query_not_the_path(self):
        url = self._opened("example_get", {"id": "7", "extra": "/etc/passwd"})
        self.assertTrue(url.startswith("http://example:80/api/things/7?"), url)
        self.assertIn("extra=%2Fetc%2Fpasswd", url)

    def test_an_upstream_redirect_is_refused_rather_than_followed(self):
        handler = self.module.NoRedirect()
        self.assertIsNone(
            handler.redirect_request(
                None, None, 302, "Found", {}, "http://evil.example/"
            ),
            "urllib copies the request headers onto the redirect target, so "
            "following one would hand the upstream credential to whoever the "
            "upstream named",
        )


class TestUpstreamHost(unittest.TestCase):
    def _sent(self, module):
        seen = {}

        def fake_open(request, **_kwargs):
            seen["host"] = request.get_header("Host")
            seen["url"] = request.full_url
            return FakeResponse()

        spec = module.CONTRACT["tools"]["example_list"]
        with patch.object(module.OPENER, "open", fake_open):
            module.call_upstream(spec["method"], spec["path"], {})
        return seen

    def test_a_declared_upstream_host_is_sent_as_the_host_header(self):
        seen = self._sent(load(upstream_host="assets.example.org"))
        self.assertEqual("assets.example.org", seen["host"])
        self.assertEqual("http://example:80/api/things", seen["url"])

    def test_without_upstream_host_no_host_header_is_forced(self):
        self.assertIsNone(self._sent(load())["host"])

    def test_a_malformed_upstream_host_refuses_to_start(self):
        with self.assertRaises(ValueError):
            load(upstream_host="assets.example.org\r\nX-Injected: 1")


class TestConcurrencyCeiling(unittest.TestCase):
    """The declared ``concurrent_requests`` is refused past, not just declared.

    ``ThreadingHTTPServer`` starts a thread per connection and consults no
    contract, so before the handler refused the surplus itself the limit was
    validated at load time and then never applied.
    """

    def setUp(self):
        self.module = load()

    def _handle(self, request, result=None, error=None):
        handler = self.module.Handler.__new__(self.module.Handler)
        recorder = Recorder()
        handler.send_response = recorder.send_response
        handler.send_header = recorder.send_header
        handler.end_headers = recorder.end_headers
        written = []
        handler.wfile = type(
            "W", (), {"write": lambda _s, data: written.append(data)}
        )()
        handler.path = self.module.ENDPOINT
        payload = json.dumps(request).encode()
        handler.rfile = type("R", (), {"read": lambda _s, _n: payload})()
        handler.headers = {
            "Content-Length": str(len(payload)),
            "Authorization": CLIENT_AUTH,
        }

        def _dispatch(*_args):
            if error is not None:
                raise error
            return result

        with patch.object(self.module, "dispatch", _dispatch):
            handler.do_POST()
        recorder.body = b"".join(written)
        return recorder

    def test_a_request_within_the_ceiling_is_served(self):
        recorder = self._handle({"jsonrpc": "2.0", "id": 1, "method": "x"}, result={})
        self.assertEqual(200, recorder.status)

    def test_the_surplus_request_is_refused_not_queued(self):
        for _ in range(LIMITS["concurrent_requests"]):
            self.module.IN_FLIGHT.acquire()
        recorder = self._handle({"jsonrpc": "2.0", "id": 1, "method": "x"}, result={})
        self.assertEqual(503, recorder.status)
        self.assertIn("too_many_concurrent_requests", recorder.body.decode())

    def test_a_served_request_gives_its_slot_back(self):
        for _ in range(LIMITS["concurrent_requests"]):
            self._handle({"jsonrpc": "2.0", "id": 1, "method": "x"}, result={})
        recorder = self._handle({"jsonrpc": "2.0", "id": 1, "method": "x"}, result={})
        self.assertEqual(
            200,
            recorder.status,
            "a slot held past the response would let the ceiling shrink to zero "
            "over the adapter's lifetime",
        )

    def test_a_failed_request_gives_its_slot_back(self):
        for _ in range(LIMITS["concurrent_requests"]):
            self._handle(
                {"jsonrpc": "2.0", "id": 1, "method": "x"},
                error=RuntimeError("upstream down"),
            )
        recorder = self._handle({"jsonrpc": "2.0", "id": 1, "method": "x"}, result={})
        self.assertEqual(200, recorder.status)

    def test_a_notification_takes_no_slot(self):
        for _ in range(LIMITS["concurrent_requests"] * 2):
            self._handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        recorder = self._handle({"jsonrpc": "2.0", "id": 1, "method": "x"}, result={})
        self.assertEqual(200, recorder.status)


AGENT_POLICY = {
    "allow": [
        {
            "rule": "mcp(web-app-example/example_list):read",
            "target": "web-app-example/example_list",
            "actions": ["read"],
        }
    ],
    "ask": [],
    "deny": [],
}


class TestAgentCallers(unittest.TestCase):
    """Each agent authenticates with its own token and reaches only its grants."""

    def setUp(self):
        self.module = load()
        self.module.AGENT_TOKENS = {"mant0a": "tok-mant", "impl0a": "tok-impl"}
        self.module.AGENT_POLICIES = {"mant0a": AGENT_POLICY}
        self.module.CONTRACT["limits"]["request_bytes"] = 4096

    def _handle(self, agent, token, tool):
        handler = self.module.Handler.__new__(self.module.Handler)
        recorder = Recorder()
        handler.send_response = recorder.send_response
        handler.send_header = recorder.send_header
        handler.end_headers = recorder.end_headers
        written = []
        handler.wfile = type(
            "W", (), {"write": lambda _s, data: written.append(data)}
        )()
        handler.path = self.module.ENDPOINT
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": {}},
        }
        payload = json.dumps(request).encode()
        handler.rfile = type("R", (), {"read": lambda _s, _n: payload})()
        handler.headers = {
            "Content-Length": str(len(payload)),
            "Authorization": f"Bearer {token}",
            self.module.AGENT_HEADER: agent,
        }
        with patch.object(self.module, "call_upstream", lambda *_a: {"ok": True}):
            handler.do_POST()
        recorder.body = b"".join(written)
        return recorder

    def test_an_agent_reaches_a_granted_tool_with_its_own_token(self):
        self.assertEqual(200, self._handle("mant0a", "tok-mant", "example_list").status)

    def test_a_token_of_one_agent_is_refused_for_another(self):
        recorder = self._handle("impl0a", "tok-mant", "example_list")
        self.assertEqual(401, recorder.status)
        self.assertIn("unauthenticated", recorder.body.decode())

    def test_the_shared_bearer_does_not_authenticate_an_agent(self):
        self.assertEqual(401, self._handle("mant0a", "real", "example_list").status)

    def test_a_derived_consumer_bearer_does_not_authenticate_an_agent(self):
        recorder = self._handle("mant0a", derived("web-app-openwebui"), "example_list")
        self.assertEqual(401, recorder.status)

    def test_a_call_outside_the_grants_is_refused_with_the_matched_rule(self):
        recorder = self._handle("mant0a", "tok-mant", "example_get")
        self.assertEqual(403, recorder.status)
        self.assertIn(
            "firewall_refused: deny by no rule matched", recorder.body.decode()
        )

    def test_a_refused_call_is_audited_with_its_deny_reason(self):
        events = []
        with patch.object(self.module, "log", events.append):
            self._handle("mant0a", "tok-mant", "example_get")
        self.assertEqual(
            [("mant0a", "example_get", "firewall_refused: deny by no rule matched", 0)],
            [(e["consumer"], e["tool"], e["status"], e["duration_ms"]) for e in events],
        )

    def test_an_agent_without_a_policy_reaches_nothing(self):
        recorder = self._handle("impl0a", "tok-impl", "example_list")
        self.assertEqual(403, recorder.status)


class TestAuditConsumer(unittest.TestCase):
    """The audited consumer is what the bearer proves, never what a header claims."""

    FORGED: ClassVar[dict[str, str]] = {"X-Infinito-Consumer": "web-app-forged"}

    def setUp(self):
        self.module = load()
        self.module.AGENT_TOKENS = {"mant0a": "tok-mant"}
        self.module.AGENT_POLICIES = {"mant0a": AGENT_POLICY}
        self.module.CONTRACT["limits"]["request_bytes"] = 4096

    def _audited(self, headers, module=None):
        module = module or self.module
        module.CONTRACT["limits"]["request_bytes"] = 4096
        handler = module.Handler.__new__(module.Handler)
        recorder = Recorder()
        handler.send_response = recorder.send_response
        handler.send_header = recorder.send_header
        handler.end_headers = recorder.end_headers
        handler.wfile = type("W", (), {"write": lambda _s, _data: None})()
        handler.path = module.ENDPOINT
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "example_list", "arguments": {}},
        }
        payload = json.dumps(request).encode()
        handler.rfile = type("R", (), {"read": lambda _s, _n: payload})()
        handler.headers = {"Content-Length": str(len(payload)), **headers}
        events = []
        with (
            patch.object(module, "call_upstream", lambda *_a: {"ok": True}),
            patch.object(module, "log", events.append),
        ):
            handler.do_POST()
        return recorder.status, [event["consumer"] for event in events]

    def test_each_admitted_consumer_is_dispatched_and_audited_by_name(self):
        for consumer in CLIENTS:
            with self.subTest(consumer=consumer):
                self.assertEqual(
                    (200, [consumer]),
                    self._audited({"Authorization": f"Bearer {derived(consumer)}"}),
                )

    def test_a_forged_consumer_header_does_not_rename_a_client(self):
        status, consumers = self._audited({"Authorization": CLIENT_AUTH, **self.FORGED})
        self.assertEqual((200, ["web-app-openwebui"]), (status, consumers))

    def test_the_base_bearer_is_refused_on_the_client_path(self):
        self.assertEqual((401, []), self._audited({"Authorization": f"Bearer {BASE}"}))

    def test_a_bearer_derived_for_an_unadmitted_consumer_is_refused(self):
        self.assertEqual(
            (401, []),
            self._audited({"Authorization": f"Bearer {derived('web-app-openclaw')}"}),
        )

    def test_no_admitted_consumer_refuses_every_client(self):
        self.assertEqual(
            (401, []),
            self._audited({"Authorization": CLIENT_AUTH}, module=load(clients=[])),
        )

    def test_a_forged_consumer_header_does_not_rename_an_agent(self):
        status, consumers = self._audited(
            {
                "Authorization": "Bearer tok-mant",
                self.module.AGENT_HEADER: "mant0a",
                **self.FORGED,
            }
        )
        self.assertEqual(200, status)
        self.assertEqual(["mant0a"], consumers)

    def test_a_forged_header_without_a_valid_bearer_is_refused_unaudited(self):
        status, consumers = self._audited(
            {"Authorization": "Bearer wrong", **self.FORGED}
        )
        self.assertEqual((401, []), (status, consumers))


class TestContentLength(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def _handle(self, content_length):
        handler = self.module.Handler.__new__(self.module.Handler)
        recorder = Recorder()
        handler.send_response = recorder.send_response
        handler.send_header = recorder.send_header
        handler.end_headers = recorder.end_headers
        handler.wfile = type("W", (), {"write": lambda _s, _data: None})()
        handler.path = self.module.ENDPOINT
        reads = []
        handler.rfile = type(
            "R", (), {"read": lambda _s, n: reads.append(n) or b"{}"}
        )()
        handler.headers = {
            "Content-Length": content_length,
            "Authorization": CLIENT_AUTH,
        }
        handler.do_POST()
        return recorder.status, reads

    def test_a_negative_length_is_refused_before_any_read(self):
        self.assertEqual(self._handle("-1"), (400, []))

    def test_a_non_numeric_length_is_refused_before_any_read(self):
        self.assertEqual(self._handle("abc"), (400, []))


if __name__ == "__main__":
    unittest.main()
