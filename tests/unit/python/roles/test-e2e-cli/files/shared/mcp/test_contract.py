"""Unit tests for the deploy-time MCP provider contract probe."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import queue
import sys
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from . import PROJECT_ROOT

MODULE_PATH = PROJECT_ROOT / "roles/test-e2e-cli/files/shared/mcp/contract.py"

ENV = {
    "MCP_URL": "http://provider:8080/mcp",
    "MCP_TRANSPORT": "streamable_http",
    "MCP_PATH_KEY": "",
    "MCP_AUTH_HEADER": "Bearer real",
    "MCP_AUTH_MODE": "bearer",
    "MCP_CLIENT_ID": "",
    "MCP_CLIENT_SECRET": "",
    "MCP_TOKEN_URL": "",
    "MCP_EXPECTED_TOOLS": json.dumps(["a_get", "a_list"]),
    "MCP_READ_TOOL": "a_list",
    "MCP_READ_ARGUMENTS": "{}",
}


OIDC_CLIENT = {
    "MCP_CLIENT_ID": "contract-client",
    "MCP_CLIENT_SECRET": "throwaway",
    "MCP_TOKEN_URL": "http://auth.invalid/token",
}


def load(overrides=None):
    spec = importlib.util.spec_from_file_location("probe_contract", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(MODULE_PATH.parent))
    try:
        with patch.dict("os.environ", {**ENV, **(overrides or {})}, clear=False):
            spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(MODULE_PATH.parent))
    return module


def ok(tools=("a_get", "a_list"), is_error=False):
    """Return a fake rpc() honouring the contract.

    Args:
        tools: the tool names the fake server advertises.
        is_error: whether the read call reports an error result.
    """

    def rpc(method, params=None, authorization=None, url=None, notification=False):
        if authorization != "Bearer real":
            return 401, '{"error":"unauthenticated"}'
        if method == "initialize" and not (params or {}).get("clientInfo"):
            return 200, json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "error": {"code": -32602, "message": "Invalid request parameters"},
                }
            )
        if method == "initialize":
            return 200, json.dumps({"result": {"protocolVersion": "2025-06-18"}})
        if method == "tools/list":
            return 200, json.dumps(
                {"result": {"tools": [{"name": name} for name in tools]}}
            )
        return 200, json.dumps({"result": {"isError": is_error, "content": []}})

    return rpc


def erroring_at(step):
    """Return a fake rpc() answering one authenticated step with an error on 200.

    Args:
        step: the MCP method whose authenticated call carries the JSON-RPC error.
    """
    honest = ok()

    def rpc(method, params=None, authorization=None, url=None, notification=False):
        if method == step and authorization == "Bearer real":
            return 200, json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "error": {"code": -32602, "message": "Invalid params"},
                }
            )
        return honest(method, params, authorization)

    return rpc


OIDC_SSE = {"MCP_AUTH_MODE": "oidc", "MCP_TRANSPORT": "sse"}


def sse_admitting(admitted):
    """
    Args:
        admitted: the Authorization values the fake stream accepts.

    Returns:
        A fake ``SseSession`` class serving the contract to ``admitted``.
    """

    class Session:
        def __init__(self, url, authorization):
            self.accepted = authorization in admitted
            self.status = 200 if self.accepted else 401
            self.content_type = "text/event-stream" if self.accepted else "text/plain"
            self.endpoint = "/messages" if self.accepted else ""
            self.error = ""

        def open(self):
            return self

        def call(self, method, params=None, request_id=1):
            if method == "tools/list":
                return {"result": {"tools": [{"name": "a_get"}, {"name": "a_list"}]}}
            return {"result": {}}

    return Session


class TestProbeContract(unittest.TestCase):
    def test_a_conforming_provider_passes(self):
        module = load()
        with patch.object(module, "rpc", ok()):
            module.main()

    def test_an_oidc_adapter_serves_the_contract_clients_token_only(self):
        module = load({**OIDC_CLIENT, "MCP_AUTH_MODE": "oidc"})
        honest = ok()
        calls = []

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            calls.append((method, authorization))
            if authorization != "Bearer realm-token":
                return 401, '{"error":"unauthenticated"}'
            return honest(method, params, "Bearer real")

        with (
            patch.object(module, "rpc", rpc),
            patch.object(module, "client_token", lambda: "realm-token"),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            module.main()
        self.assertIn(("tools/list", "Bearer realm-token"), calls)
        self.assertIn(("initialize", "Bearer real"), calls)
        self.assertIn("OK", stdout.getvalue())

    def test_an_oidc_adapter_still_admitting_the_static_bearer_fails(self):
        module = load({**OIDC_CLIENT, "MCP_AUTH_MODE": "oidc"})
        with (
            patch.object(module, "rpc", ok()),
            patch.object(module, "client_token", lambda: "realm-token"),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("REJECTED static-bearer", stderr.getvalue())

    def test_an_oidc_sse_adapter_serves_the_contract_clients_token_only(self):
        module = load({**OIDC_CLIENT, **OIDC_SSE})
        with (
            patch.object(module, "SseSession", sse_admitting(["Bearer realm-token"])),
            patch.object(module, "client_token", lambda: "realm-token"),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            module.main()
        self.assertIn("OK", stdout.getvalue())

    def test_negative_control_an_oidc_sse_adapter_admitting_the_static_bearer_fails(
        self,
    ):
        module = load({**OIDC_CLIENT, **OIDC_SSE})
        admitting = sse_admitting(["Bearer realm-token", "Bearer real"])
        with (
            patch.object(module, "SseSession", admitting),
            patch.object(module, "client_token", lambda: "realm-token"),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn("OK", stdout.getvalue())
        self.assertIn("REJECTED static-bearer", stderr.getvalue())

    def test_oidc_mode_without_the_contract_client_fails_and_never_prints_ok(self):
        module = load({"MCP_AUTH_MODE": "oidc"})

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            return 401, '{"error":"unauthenticated"}'

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn("OK", stdout.getvalue())
        self.assertIn("REJECTED", stderr.getvalue())
        self.assertIn("MCP_CLIENT_ID", stderr.getvalue())

    def test_the_contract_client_signs_in_with_the_client_credentials_grant(self):
        module = load({**OIDC_CLIENT, "MCP_AUTH_MODE": "oidc"})
        sent = []

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def urlopen(request, timeout=None):
            sent.append(urllib.parse.parse_qs(request.data.decode()))
            return Answer(json.dumps({"access_token": "realm-token"}).encode())

        with patch.object(module.urllib.request, "urlopen", urlopen):
            self.assertEqual("realm-token", module.client_token())
        self.assertEqual(["client_credentials"], sent[0]["grant_type"])
        self.assertEqual([OIDC_CLIENT["MCP_CLIENT_ID"]], sent[0]["client_id"])

    def test_a_refused_contract_client_fails_the_run(self):
        module = load({**OIDC_CLIENT, "MCP_AUTH_MODE": "oidc"})

        def urlopen(request, timeout=None):
            raise module.urllib.error.HTTPError(
                request.full_url, 401, "unauthorized", {}, None
            )

        with (
            patch.object(module.urllib.request, "urlopen", urlopen),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.client_token()
        self.assertIn("REJECTED", stderr.getvalue())

    def test_an_unknown_auth_mode_fails_closed(self):
        module = load({"MCP_AUTH_MODE": "none"})
        with (
            patch.object(module, "rpc", ok()),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            module.main()

    def test_an_endpoint_that_answers_without_a_credential_fails(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            return 200, json.dumps({"result": {"tools": []}})

        with patch.object(module, "rpc", rpc), self.assertRaises(SystemExit):
            module.main()

    def test_an_endpoint_that_accepts_a_wrong_credential_fails(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization is None:
                return 401, "{}"
            return 200, json.dumps({"result": {"tools": [{"name": "a_get"}]}})

        with patch.object(module, "rpc", rpc), self.assertRaises(SystemExit):
            module.main()

    def test_a_bare_401_without_a_json_rpc_body_still_counts_as_refused(self):
        module = load()
        conforming = ok()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization != "Bearer real":
                return 401, "401: Unauthorized"
            return conforming(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()

    def test_a_404_html_page_counts_as_refused(self):
        module = load()
        conforming = ok()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization != "Bearer real":
                return 404, "<!DOCTYPE html><html><body>Not Found</body></html>"
            return conforming(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()

    def test_an_endpoint_that_hands_out_a_session_without_a_credential_fails(self):
        module = load()
        conforming = ok()
        stderr = io.StringIO()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization is None and method == "initialize":
                return 200, json.dumps(
                    {"result": {"protocolVersion": "2025-06-18", "capabilities": {}}}
                )
            return conforming(method, params, authorization)

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("REJECTED", stderr.getvalue())

    def test_a_502_without_a_json_rpc_body_keeps_the_caller_retrying(self):
        module = load()
        stderr = io.StringIO()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            return 502, "<html><body>Bad Gateway</body></html>"

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn("REJECTED", stderr.getvalue())

    def test_the_unauthenticated_handshake_does_not_leak_its_session(self):
        module = load()
        conforming = ok()
        module.SESSION["id"] = "authenticated-session"

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization != "Bearer real":
                module.SESSION["id"] = "anonymous-session"
                return 401, "401: Unauthorized"
            return conforming(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()
        self.assertEqual(module.SESSION["id"], "authenticated-session")

    def test_a_200_without_a_json_rpc_body_keeps_the_caller_retrying(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            return 200, "<br />Fatal error: uncaught Error"

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn("REJECTED", stderr.getvalue())

    def test_an_extra_upstream_tool_fails_closed(self):
        module = load()
        stderr = io.StringIO()
        with (
            patch.object(module, "rpc", ok(tools=("a_get", "a_list", "a_delete"))),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("a_delete", stderr.getvalue())

    def test_a_missing_declared_tool_fails(self):
        module = load()
        with (
            patch.object(module, "rpc", ok(tools=("a_get",))),
            self.assertRaises(SystemExit),
        ):
            module.main()

    def test_a_read_call_returning_an_error_result_fails(self):
        module = load()
        stderr = io.StringIO()
        with (
            patch.object(module, "rpc", ok(is_error=True)),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("error result", stderr.getvalue())

    def test_a_json_rpc_error_on_200_fails_each_authenticated_step(self):
        for step in ("initialize", "tools/list", "tools/call"):
            with self.subTest(step=step):
                module = load()
                stderr = io.StringIO()
                with (
                    patch.object(module, "rpc", erroring_at(step)),
                    contextlib.redirect_stderr(stderr),
                    self.assertRaises(SystemExit),
                ):
                    module.main()
                self.assertIn("REJECTED", stderr.getvalue())
                self.assertIn("Invalid params", stderr.getvalue())

    def test_every_initialize_names_its_client(self):
        module = load()
        honest = ok()
        seen = []

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if method == "initialize":
                seen.append((params or {}).get("clientInfo"))
            return honest(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(seen))

    def test_rpc_error_reads_only_a_json_rpc_error_object(self):
        module = load()
        cases = {
            "<br />Fatal error": None,
            "": None,
            "null": None,
            "[1]": None,
            '"text"': None,
            '{"result": {}}': None,
            '{"error": {"code": 1}}': {"code": 1},
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                self.assertEqual(module.rpc_error(body), expected)

    def test_the_read_call_is_skipped_when_none_is_declared(self):
        module = load({"MCP_READ_TOOL": ""})
        calls = []

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            calls.append(method)
            return ok()(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()
        self.assertNotIn("tools/call", calls)

    def test_a_provider_that_has_not_started_keeps_the_caller_retrying(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if method != "tools/call":
                return ok()(method, params, authorization)
            return 502, json.dumps(
                {
                    "error": {
                        "code": -32000,
                        "message": "upstream_error",
                        "data": {"upstream_status": 503},
                    }
                }
            )

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn("REJECTED", stderr.getvalue())

    def test_a_provider_refusing_the_adapter_credential_fails_closed(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if method != "tools/call":
                return ok()(method, params, authorization)
            return 502, json.dumps(
                {
                    "error": {
                        "code": -32000,
                        "message": "upstream_error",
                        "data": {"upstream_status": 401},
                    }
                }
            )

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("REJECTED", stderr.getvalue())

    def test_an_adapter_refusing_its_base_bearer_with_401_passes(self):
        module = load({"MCP_BASE_AUTH_HEADER": "Bearer base"})
        presented = []
        honest = ok()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            presented.append(authorization)
            return honest(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()
        self.assertIn("Bearer base", presented)

    def test_an_adapter_accepting_its_base_bearer_fails(self):
        module = load({"MCP_BASE_AUTH_HEADER": "Bearer base"})
        honest = ok()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization == "Bearer base":
                authorization = "Bearer real"
            return honest(method, params, authorization)

        with patch.object(module, "rpc", rpc), self.assertRaises(SystemExit):
            module.main()

    def test_a_base_bearer_refused_with_another_status_fails(self):
        module = load({"MCP_BASE_AUTH_HEADER": "Bearer base"})
        honest = ok()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization == "Bearer base":
                return 403, json.dumps({"error": {"code": -32600, "message": "no"}})
            return honest(method, params, authorization)

        with patch.object(module, "rpc", rpc), self.assertRaises(SystemExit):
            module.main()

    def test_every_request_carries_the_correlation_id(self):
        module = load({"MCP_CORRELATION_ID": "probe-1"})
        sent = []

        def urlopen(request, timeout=None):
            sent.append(request.get_header("X-correlation-id"))
            raise OSError("offline")

        with patch.object(module.urllib.request, "urlopen", urlopen):
            module.rpc("tools/call", {"name": "a_list"}, authorization="Bearer real")
        self.assertEqual(["probe-1"], sent)

    def test_no_correlation_id_is_sent_without_one(self):
        module = load({"MCP_CORRELATION_ID": ""})
        sent = []

        def urlopen(request, timeout=None):
            sent.append(request.get_header("X-correlation-id"))
            raise OSError("offline")

        with patch.object(module.urllib.request, "urlopen", urlopen):
            module.rpc("tools/call", {"name": "a_list"}, authorization="Bearer real")
        self.assertEqual([None], sent)

    def test_the_session_id_is_carried_after_initialize(self):
        module = load()
        module.SESSION["id"] = ""
        seen = []

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            seen.append((method, module.SESSION["id"]))
            if method == "initialize":
                module.SESSION["id"] = "sess-1"
            return ok()(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()
        after_initialize = [
            session for method, session in seen if method == "tools/list"
        ]
        self.assertEqual(
            after_initialize[-1],
            "sess-1",
            "a streamable-HTTP server answers 404 'Invalid session ID' without it",
        )
        self.assertIn(
            "notifications/initialized",
            [method for method, _ in seen],
            "servers built on mcp-go serve no tools until the client confirms",
        )

    def test_an_event_stream_framed_response_is_parsed(self):
        module = load()
        self.assertEqual(
            module.json_body(
                "text/event-stream",
                'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{}}\n\n',
            ),
            '{"jsonrpc":"2.0","id":1,"result":{}}',
            "streamable HTTP may answer a POST with a stream carrying the same object",
        )
        self.assertEqual(
            module.json_body("application/json", '{"result":{}}'),
            '{"result":{}}',
        )

    def test_a_json_rpc_error_counts_as_a_refusal(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization != "Bearer real":
                return 200, json.dumps(
                    {"jsonrpc": "2.0", "error": {"code": -32603, "message": "no token"}}
                )
            return ok()(method, params, authorization)

        with patch.object(module, "rpc", rpc):
            module.main()

    def test_a_served_response_without_an_error_still_fails(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            if authorization != "Bearer real":
                return 200, json.dumps({"jsonrpc": "2.0", "result": {}})
            return ok()(method, params, authorization)

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("unauthenticated probe answered 200", stderr.getvalue())

    def test_an_unreachable_endpoint_keeps_the_caller_retrying(self):
        module = load()

        def rpc(method, params=None, authorization=None, url=None, notification=False):
            return 0, "unreachable: connection refused"

        with (
            patch.object(module, "rpc", rpc),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn(
            "REJECTED",
            stderr.getvalue(),
            "a sidecar that has not started yet must not settle the retry loop",
        )


KEY = "k" * 32
TOOLS = ("list_databases", "list_tables", "get_table_schema")

PING_SECONDS = 1
IDLE_SECONDS = 30


class FakeProvider:
    """Serves one SSE MCP surface, guarded by the key in its URL path."""

    def __init__(
        self,
        tools=TOOLS,
        guarded=True,
        preamble_frames=1,
        is_error=False,
        error_at=None,
    ):
        """
        Args:
            tools: the tool names ``tools/list`` advertises.
            guarded: whether a wrong path key is refused.
            preamble_frames: comment frames sent before the endpoint event.
            is_error: whether ``tools/call`` reports an error result.
            error_at: the method answered with a JSON-RPC error, or None.
        """
        self.tools = tuple(tools)
        self.guarded = guarded
        self.preamble_frames = preamble_frames
        self.is_error = is_error
        self.error_at = error_at
        self.sessions: dict[str, queue.Queue] = {}
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self):
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/mcp/{KEY}/sse"

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def _handler(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                parts = self.path.strip("/").split("/")
                if len(parts) != 3 or parts[0] != "mcp" or parts[2] != "sse":
                    self.send_error(404)
                    return
                if provider.guarded and parts[1] != KEY:
                    self.send_response(401)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                session_id = f"s{len(provider.sessions)}"
                provider.sessions[session_id] = queue.Queue()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for _ in range(provider.preamble_frames):
                    self._chunk(b": ping\n\n")
                self._chunk(
                    f"event: endpoint\ndata: /mcp/messages/?session_id={session_id}"
                    f"\n\n".encode()
                )
                deadline = time.monotonic() + IDLE_SECONDS
                while time.monotonic() < deadline:
                    try:
                        message = provider.sessions[session_id].get(
                            timeout=PING_SECONDS
                        )
                    except queue.Empty:
                        message = None
                    try:
                        if message is None:
                            self._chunk(b": ping\n\n")
                        else:
                            self._chunk(f"event: message\ndata: {message}\n\n".encode())
                    except OSError:
                        return

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                if not parsed.path.startswith("/mcp/messages/"):
                    self.send_error(405)
                    return
                session_id = urllib.parse.parse_qs(parsed.query).get(
                    "session_id", [""]
                )[0]
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()

                method = payload.get("method")
                answer = {"jsonrpc": "2.0", "id": payload.get("id")}
                if method == provider.error_at:
                    answer["error"] = {"code": -32602, "message": "Invalid params"}
                elif method == "initialize":
                    answer["result"] = {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                    }
                elif method == "tools/list":
                    answer["result"] = {
                        "tools": [{"name": name} for name in provider.tools]
                    }
                else:
                    answer["result"] = {"isError": provider.is_error, "content": []}
                provider.sessions[session_id].put(json.dumps(answer))

            def _chunk(self, body):
                self.wfile.write(f"{len(body):X}\r\n".encode() + body + b"\r\n")
                self.wfile.flush()

        return Handler


def sse_env(provider, tools=TOOLS, read_tool="list_databases"):
    """Return the probe environment addressing one fake SSE provider.

    Args:
        provider: the FakeProvider to address.
        tools: the tool names the contract declares.
        read_tool: the deterministic read tool, or "" for none.
    """
    return {
        "MCP_URL": provider.url,
        "MCP_TRANSPORT": "sse",
        "MCP_PATH_KEY": KEY,
        "MCP_EXPECTED_TOOLS": json.dumps(sorted(tools)),
        "MCP_READ_TOOL": read_tool,
        "MCP_READ_ARGUMENTS": "{}",
    }


class TestSseSessionProbe(unittest.TestCase):
    def serve(self, **kwargs):
        provider = FakeProvider(**kwargs)
        self.addCleanup(provider.stop)
        return provider

    def test_a_conforming_sse_provider_passes(self):
        provider = self.serve()
        load(sse_env(provider)).main()

    def test_an_extra_upstream_tool_fails_closed(self):
        provider = self.serve(tools=(*TOOLS, "delete_rows"))
        module = load(sse_env(provider, tools=TOOLS))
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("delete_rows", stderr.getvalue())

    def test_a_read_call_returning_an_error_result_fails(self):
        provider = self.serve(is_error=True)
        module = load(sse_env(provider))
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("error result", stderr.getvalue())

    def test_an_endpoint_serving_any_path_key_fails(self):
        provider = self.serve(guarded=False)
        module = load(sse_env(provider))
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("unauthenticated probe answered 200", stderr.getvalue())

    def test_a_json_rpc_error_on_tools_list_names_the_error(self):
        provider = self.serve(error_at="tools/list")
        module = load(sse_env(provider))
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("authenticated tools/list returned", stderr.getvalue())

    def test_a_long_preamble_does_not_hide_the_endpoint_announcement(self):
        provider = self.serve(preamble_frames=6)
        load(sse_env(provider)).main()

    def test_an_unreachable_stream_keeps_the_caller_retrying(self):
        module = load(
            {
                "MCP_URL": f"http://127.0.0.1:1/mcp/{KEY}/sse",
                "MCP_TRANSPORT": "sse",
                "MCP_PATH_KEY": KEY,
                "MCP_EXPECTED_TOOLS": "[]",
                "MCP_READ_TOOL": "",
                "MCP_READ_ARGUMENTS": "{}",
            }
        )
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertNotIn("REJECTED", stderr.getvalue())

    def test_a_key_absent_from_the_probed_url_fails(self):
        provider = self.serve()
        module = load({**sse_env(provider), "MCP_PATH_KEY": "z" * 32})
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit),
        ):
            module.main()
        self.assertIn("absent from the probed URL", stderr.getvalue())


NEGOTIATED = "2025-03-26"


class StrictProvider:
    def __init__(self):
        self.seen = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self):
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/mcp"

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def _handler(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                method = payload.get("method")
                version = self.headers.get("MCP-Protocol-Version")
                status, answer = 200, {"jsonrpc": "2.0", "id": payload.get("id")}
                if self.headers.get("Authorization") != "Bearer real":
                    status, answer["error"] = 401, {"code": -32001, "message": "no"}
                elif method == "initialize":
                    answer["result"] = {"protocolVersion": NEGOTIATED}
                elif version != NEGOTIATED:
                    status = 400
                    answer["error"] = {
                        "code": -32600,
                        "message": "MCP-Protocol-Version header is required",
                    }
                elif method == "tools/list":
                    answer["result"] = {
                        "tools": [{"name": "a_get"}, {"name": "a_list"}]
                    }
                else:
                    answer["result"] = {"isError": False, "content": []}
                if method != "initialize":
                    provider.seen.append((method, version))
                body = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler


class TestProtocolVersionHeader(unittest.TestCase):
    def test_every_request_after_initialize_names_the_negotiated_version(self):
        provider = StrictProvider()
        self.addCleanup(provider.stop)
        load({"MCP_URL": provider.url}).main()
        self.assertEqual(
            provider.seen,
            [
                ("notifications/initialized", NEGOTIATED),
                ("tools/list", NEGOTIATED),
                ("tools/call", NEGOTIATED),
            ],
        )


if __name__ == "__main__":
    unittest.main()
