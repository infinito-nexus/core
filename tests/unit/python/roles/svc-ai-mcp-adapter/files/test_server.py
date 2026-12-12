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

from utils.networks.reachability import TOR, network

from . import PROJECT_ROOT
from ._tokens import ISSUER, JWKS_URL, NOW, Realm, claims

FILES_DIR = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python"
MODULE_PATH = FILES_DIR / "server.py"

BASE = "real"
CLIENTS = ["web-app-hermes", "web-app-openwebui"]


def derived(consumer, base=BASE):
    """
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

CLIENT = "web-app-openwebui"
BEARER_ENV = {
    "ADAPTER_AUTH_MODE": "bearer",
    "ADAPTER_BEARER": BASE,
    "ADAPTER_CLIENTS": json.dumps(CLIENTS),
}


def load(auth_env=None, clients=CLIENTS, **overrides):
    """Import the adapter server the way the image lays it out.

    Args:
        auth_env: authentication variables replacing the ``bearer`` mode ones.
        clients: the ``ADAPTER_CLIENTS`` the ``bearer`` mode sidecar is started
            with.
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
            "ADAPTER_PORT": "8080",
            **(auth_env or {**BEARER_ENV, "ADAPTER_CLIENTS": json.dumps(clients)}),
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


AUDIENCE = "mcp-adapter-web-app-example"
OTHER_AUDIENCE = "mcp-adapter-web-app-other"
OIDC_ENV = {
    "ADAPTER_AUTH_MODE": "oidc",
    "ADAPTER_OIDC_ISSUER": ISSUER,
    "ADAPTER_OIDC_JWKS_URL": JWKS_URL,
    "ADAPTER_OIDC_AUDIENCE": AUDIENCE,
    "ADAPTER_OIDC_AZP": json.dumps(["agent-broker"]),
    "ADAPTER_OIDC_AGENTS": json.dumps({"agent-mant0a": "mant0a"}),
    "ADAPTER_OIDC_ONION_SUFFIX": network(TOR).suffix,
    "ADAPTER_OIDC_GROUP": "/roles/web-app-example/mcp",
    "ADAPTER_OIDC_GROUPS_CLAIM": "groups",
    "ADAPTER_BEARER": BASE,
    "ADAPTER_CLIENTS": json.dumps([CLIENT]),
}
APP_GROUP = OIDC_ENV["ADAPTER_OIDC_GROUP"]
CALLER = "agent-broker"
OPENWEBUI = "openwebui"


def oidc_module(realm, audience=AUDIENCE):
    """
    Args:
        realm: the realm whose key the module's verifier trusts.
        audience: the audience the module's verifier checks.

    Returns:
        The server loaded in ``oidc`` mode, its key set served from ``realm``
        and its clock fixed at the tokens' issue time.
    """
    module = load(auth_env=OIDC_ENV)
    module.VERIFIER = module.oidc.Verifier(
        ISSUER,
        JWKS_URL,
        audience,
        json.loads(OIDC_ENV["ADAPTER_OIDC_AZP"]),
        json.loads(OIDC_ENV["ADAPTER_OIDC_AGENTS"]),
        fetch=lambda _url: realm.jwks(),
        clock=lambda: NOW,
    )
    module.CONTRACT["limits"]["request_bytes"] = 4096
    return module


def call(module, authorization, tool="example_list", extra=None, opener=None):
    """
    Args:
        module: the loaded server.
        authorization: the ``Authorization`` header value.
        tool: the tool the caller asks for.
        extra: further request headers.
        opener: stands in for the upstream opener; answers ``{}`` by default.

    Returns:
        The recorder of the handled ``tools/call``.
    """
    handler = module.Handler.__new__(module.Handler)
    recorder = Recorder()
    handler.send_response = recorder.send_response
    handler.send_header = recorder.send_header
    handler.end_headers = recorder.end_headers
    written = []
    handler.wfile = type("W", (), {"write": lambda _s, data: written.append(data)})()
    handler.path = module.ENDPOINT
    payload = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": {}},
        }
    ).encode()
    handler.rfile = type("R", (), {"read": lambda _s, _n: payload})()
    handler.headers = {
        "Content-Length": str(len(payload)),
        "Authorization": authorization,
        **(extra or {}),
    }
    fake = opener or (lambda *_a, **_k: FakeResponse())
    with patch.object(module.OPENER, "open", fake):
        handler.do_POST()
    recorder.body = b"".join(written)
    return recorder


class TestAuthModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.realm = Realm()

    def user_token(self, audience=AUDIENCE, client=CALLER, **overrides):
        values = {"groups": [APP_GROUP], **overrides}
        return self.realm.token(claims(audience, client, **values))

    def test_oidc_mode_accepts_a_verified_keycloak_token(self):
        module = oidc_module(self.realm)
        self.assertEqual(200, call(module, f"Bearer {self.user_token()}").status)

    def test_an_openwebui_user_token_is_refused(self):
        module = oidc_module(self.realm)
        for name, token in (
            ("even with the adapter audience", self.user_token(client=OPENWEBUI)),
            (
                "as Open WebUI forwards it to the broker",
                self.user_token(audience="agent-broker", client=OPENWEBUI),
            ),
        ):
            with self.subTest(token=name):
                self.assertEqual(401, call(module, f"Bearer {token}").status)

    def test_a_caller_without_the_app_group_is_refused(self):
        module = oidc_module(self.realm)
        outsider = self.user_token(groups=["/roles/web-app-other/mcp"])
        self.assertEqual(403, call(module, f"Bearer {outsider}").status)

    def test_the_group_check_catches_an_adapter_without_it(self):
        module = oidc_module(self.realm)
        outsider = self.user_token(groups=[])
        with patch.object(module.oidc, "holds_group", lambda *_args: True):
            self.assertEqual(
                200,
                call(module, f"Bearer {outsider}").status,
                "the outsider would pass an adapter without the group check",
            )

    def test_a_malformed_key_set_answers_503(self):
        module = oidc_module(self.realm)
        module.VERIFIER._fetch = lambda _url: [{"kty": "RSA"}]
        self.assertEqual(503, call(module, f"Bearer {self.user_token()}").status)

    def test_oidc_mode_requires_the_group_settings(self):
        with self.assertRaises(ValueError):
            load(auth_env={**OIDC_ENV, "ADAPTER_OIDC_GROUP": ""})

    def test_oidc_mode_refuses_the_base_and_every_unadmitted_bearer(self):
        module = oidc_module(self.realm)
        for name, bearer in (
            ("own base bearer", BASE),
            ("bearer of a consumer not admitted", derived("web-app-flowise")),
        ):
            with self.subTest(bearer=name):
                self.assertEqual(401, call(module, f"Bearer {bearer}").status)

    def test_oidc_mode_admits_a_static_consumer_by_its_own_bearer(self):
        module = oidc_module(self.realm)
        events = []
        with patch.object(module, "log", events.append):
            recorder = call(
                module,
                CLIENT_AUTH,
                extra={"X-Infinito-Consumer": "web-app-forged"},
            )
        self.assertEqual(200, recorder.status)
        self.assertEqual([CLIENT], [event["consumer"] for event in events])

    def test_negative_control_an_adapter_admitting_the_base_is_caught(self):
        module = oidc_module(self.realm)
        with patch.object(module.auth, "consumer_bearer", lambda base, _c: base):
            self.assertEqual(200, call(module, f"Bearer {BASE}").status)

    def test_a_consumer_bearer_works_through_a_keycloak_outage(self):
        module = oidc_module(self.realm)
        module.VERIFIER._fetch = lambda _url: [{"kty": "RSA"}]
        self.assertEqual(200, call(module, CLIENT_AUTH).status)
        self.assertEqual(503, call(module, f"Bearer {self.user_token()}").status)

    def test_oidc_mode_refuses_a_token_for_the_broker(self):
        module = oidc_module(self.realm)
        token = self.user_token(audience="agent-broker")
        self.assertEqual(401, call(module, f"Bearer {token}").status)

    def test_a_token_for_another_adapter_is_refused(self):
        module = oidc_module(self.realm)
        token = self.user_token(audience=OTHER_AUDIENCE)
        self.assertEqual(401, call(module, f"Bearer {token}").status)

    def test_negative_control_a_shared_audience_lets_the_token_through(self):
        module = oidc_module(self.realm, audience=OTHER_AUDIENCE)
        token = self.user_token(audience=OTHER_AUDIENCE)
        self.assertEqual(200, call(module, f"Bearer {token}").status)

    def test_bearer_mode_admits_derived_bearers_only(self):
        module = load()
        module.CONTRACT["limits"]["request_bytes"] = 4096
        self.assertEqual(200, call(module, CLIENT_AUTH).status)
        for name, authorization in (
            ("base bearer", f"Bearer {BASE}"),
            ("keycloak token", f"Bearer {self.user_token()}"),
            ("unadmitted consumer", f"Bearer {derived('web-app-flowise')}"),
        ):
            with self.subTest(authorization=name):
                self.assertEqual(401, call(module, authorization).status)

    def test_a_consumer_bearer_with_an_agent_header_is_refused(self):
        module = load()
        module.CONTRACT["limits"]["request_bytes"] = 4096
        recorder = call(module, CLIENT_AUTH, extra={module.AGENT_HEADER: CLIENT})
        self.assertEqual(401, recorder.status)

    def test_malformed_clients_refuse_to_start(self):
        for clients in ('{"a": 1}', '["", "x"]', "[1]"):
            with self.subTest(clients=clients), self.assertRaises(ValueError):
                load(auth_env={**BEARER_ENV, "ADAPTER_CLIENTS": clients})

    def test_an_unknown_mode_refuses_to_start(self):
        with self.assertRaises(ValueError):
            load(auth_env={"ADAPTER_AUTH_MODE": "none"})

    def test_an_agent_header_cannot_turn_a_user_into_an_agent(self):
        module = oidc_module(self.realm)
        module.AGENT_POLICIES = {"mant0a": AGENT_POLICY}
        events = []
        with patch.object(module, "log", events.append):
            call(
                module,
                f"Bearer {self.user_token()}",
                extra={module.AGENT_HEADER: "mant0a"},
            )
        self.assertEqual(["biber"], [event["consumer"] for event in events])


class TestAgentTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.realm = Realm()

    def setUp(self):
        self.module = oidc_module(self.realm)
        self.module.AGENT_POLICIES = {"mant0a": AGENT_POLICY}

    def agent_call(self, tool):
        token = self.realm.token(
            claims(
                AUDIENCE,
                "agent-mant0a",
                username="mant0a",
                owner="uid=biber,ou=users,dc=example",
                groups=[APP_GROUP],
            )
        )
        return call(self.module, f"Bearer {token}", tool)

    def test_an_agent_token_reaches_a_granted_tool(self):
        self.assertEqual(200, self.agent_call("example_list").status)

    def test_an_agent_token_is_held_to_its_firewall(self):
        recorder = self.agent_call("example_get")
        self.assertEqual(403, recorder.status)
        self.assertIn("firewall_refused", recorder.body.decode())


def upstream_carries(module, token):
    """
    Args:
        module: the server loaded in ``oidc`` mode.
        token: the caller's access token, presented to the adapter.

    Returns:
        Whether the call reached the upstream and any header of that upstream
        request carries ``token``.
    """
    seen = []

    def fake_open(request, **_kwargs):
        seen.extend(str(value) for _name, value in request.header_items())
        return FakeResponse()

    status = call(module, f"Bearer {token}", opener=fake_open).status
    if status != 200 or not seen:
        raise AssertionError(f"the call never reached the upstream: {status}")
    return any(token in value for value in seen)


class TestNoTokenPassthrough(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.realm = Realm()

    def setUp(self):
        self.module = oidc_module(self.realm)
        self.module.UPSTREAM_KEY = "upstream-service-key"
        self.token = self.realm.token(claims(AUDIENCE, CALLER, groups=[APP_GROUP]))

    def test_the_caller_token_never_goes_upstream(self):
        self.assertFalse(upstream_carries(self.module, self.token))

    def test_the_passthrough_check_catches_a_forwarding_adapter(self):
        forwarding = {"Authorization": f"Bearer {self.token}"}
        with patch.object(self.module, "upstream_headers", lambda: forwarding):
            self.assertTrue(upstream_carries(self.module, self.token))


if __name__ == "__main__":
    unittest.main()
