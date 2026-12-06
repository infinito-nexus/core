from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import unittest
import unittest.mock

from utils.networks.reachability import TOR, network

from . import PROJECT_ROOT

ADAPTER_PYTHON = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python"
BROKER_PYTHON = PROJECT_ROOT / "roles/svc-ai-agent-broker/files/python"
ENVIRONMENT = {
    "BROKER_PORT": "8080",
    "BROKER_OIDC_ISSUER": "https://auth.example/realms/example",
    "BROKER_OIDC_JWKS_URL": "https://auth.example/realms/example/certs",
    "BROKER_OIDC_AUDIENCE": "agent-broker",
    "BROKER_OIDC_AZP": json.dumps(["openwebui-web"]),
    "BROKER_OIDC_AGENTS": json.dumps({}),
    "BROKER_OIDC_ONION_SUFFIX": network(TOR).suffix,
    "BROKER_GROUPS_CLAIM": "groups",
    "LITELLM_URL": "http://litellm:4000",
    "LITELLM_KEY": "throwaway",
    "REQUEST_TIMEOUT": "30",
    "AGENT_PLATFORMS": json.dumps({"hermes": {"request_model": "hermes-agent"}}),
    "AGENT_ROLES": json.dumps({}),
    "AGENT_OWNER_ALIASES": json.dumps({}),
    "ENGINE_SOCKET": "/nonexistent.sock",
    "MAX_RUNNING": "1",
    "ENGINE_MODE": "compose",
    "AGENT_RUNTIME": "runc",
    "BROKER_ALIAS": "agent-broker",
    "AGENT_MODEL": "model",
    "AGENT_CONTEXT": "",
    "IDLE_STOP": "false",
    "IDLE_MINUTES": "1",
    "START_TIMEOUT": "1",
}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(BROKER_PYTHON))
_load("oidc", ADAPTER_PYTHON / "oidc.py")
_REPOSITORY_AGENTS = sys.modules.get("agents")
try:
    _load("agents", BROKER_PYTHON / "agents.py")
    with unittest.mock.patch.dict("os.environ", ENVIRONMENT):
        server = _load("broker_server", BROKER_PYTHON / "server.py")
finally:
    if _REPOSITORY_AGENTS is None:
        sys.modules.pop("agents", None)
    else:
        sys.modules["agents"] = _REPOSITORY_AGENTS


class OpenModelListHandler(server.Handler):
    def do_GET(self):  # noqa: N802 - overrides BaseHTTPRequestHandler.do_GET
        if self.path == "/v1/models":
            self._json(200, {"object": "list", "data": []})
            return
        super().do_GET()


def handler_for(
    path: str,
    headers: dict,
    body: bytes,
    sent: list[tuple[int, dict]],
    handler_class: type = server.Handler,
) -> object:
    """
    Args:
        path: the request path.
        headers: the request headers.
        body: the bytes the request body stream holds.
        sent: collects every ``(status, payload)`` the handler answers.
        handler_class: the handler under test.

    Returns:
        A handler for that request that answers into ``sent``.
    """
    handler = handler_class.__new__(handler_class)
    handler.path = path
    handler.headers = headers
    handler.rfile = io.BytesIO(body)
    handler._json = lambda status, payload: sent.append((status, payload))
    return handler


def answers(
    method: str,
    path: str,
    headers: dict | None = None,
    handler_class: type = server.Handler,
) -> list[tuple[int, dict]]:
    """
    Args:
        method: ``GET`` or ``POST``.
        path: the request path.
        headers: the request headers; none by default.
        handler_class: the handler under test.

    Returns:
        Every ``(status, payload)`` the handler answered.
    """
    sent: list[tuple[int, dict]] = []
    handler = handler_for(path, headers or {}, b"", sent, handler_class)
    getattr(handler, f"do_{method}")()
    return sent


def statuses(sent: list[tuple[int, dict]]) -> list[int]:
    return [status for status, _ in sent]


VERIFIED = server.identity.Caller(
    username="biber", subject="s-1", client="openwebui-web", agent=False, claims={}
)


def _check_tokenless_refused(case: unittest.TestCase, handler_class) -> None:
    for method, path in (
        ("GET", "/v1/models"),
        ("GET", "/v1/other"),
        ("POST", "/v1/chat/completions"),
    ):
        sent = answers(method, path, handler_class=handler_class)
        case.assertEqual([401], statuses(sent), (method, path))


class TestTokenEdge(unittest.TestCase):
    def test_every_call_without_a_token_is_refused(self) -> None:
        _check_tokenless_refused(self, server.Handler)

    def test_negative_control_an_open_model_list_is_caught(self) -> None:
        with self.assertRaises(AssertionError):
            _check_tokenless_refused(self, OpenModelListHandler)

    def test_a_verified_caller_gets_the_model_list(self) -> None:
        with unittest.mock.patch.object(
            server.identity, "caller", lambda _headers, _verifier: VERIFIED
        ):
            [(status, payload)] = answers("GET", "/v1/models")
        self.assertEqual(200, status)
        self.assertIn("hermes", [model["id"] for model in payload["data"]])

    def test_every_refused_token_gets_the_same_answer(self) -> None:
        refusals = [
            answers("POST", "/v1/chat/completions", headers)
            for headers in ({}, {"Authorization": "Bearer not.a.token"})
        ]
        self.assertEqual(
            [[(401, "invalid_token")]] * 2,
            [[(s, p["error"]["message"]) for s, p in sent] for sent in refusals],
        )


def _failed_start(owner_lookup, failing: str) -> tuple[list[int], list[str]]:
    sent: list[tuple[int, dict]] = []
    logged: list[str] = []
    body = json.dumps({"model": "hermes"}).encode()
    handler = handler_for(
        "/v1/chat/completions", {"Content-Length": str(len(body))}, body, sent
    )
    with contextlib.ExitStack() as stack:
        stack.enter_context(
            unittest.mock.patch.object(
                server.identity, "caller", lambda _headers, _verifier: VERIFIED
            )
        )
        stack.enter_context(
            unittest.mock.patch.dict(server.PLATFORMS["hermes"], {"group": "/g"})
        )
        stack.enter_context(
            unittest.mock.patch.object(server.identity, "entitled_owner", owner_lookup)
        )
        stack.enter_context(
            unittest.mock.patch.object(
                server.AGENTS, failing, side_effect=server.EngineError("down")
            )
        )
        stack.enter_context(
            unittest.mock.patch.object(
                server,
                "log",
                lambda event, **fields: logged.append((event, fields["owner"])),
            )
        )
        handler.do_POST()
    return statuses(sent), [owner for event, owner in logged if event == "agent_failed"]


class TestEngineFailure(unittest.TestCase):
    def test_an_engine_failure_while_naming_the_owner_answers_502(self) -> None:
        self.assertEqual(
            ([502], [VERIFIED.username]),
            _failed_start(lambda *args: args[-1]("legacy"), "exists"),
        )

    def test_a_failed_start_names_the_resolved_owner(self) -> None:
        self.assertEqual(
            ([502], ["sub:s-1"]), _failed_start(lambda *_args: "sub:s-1", "ensure")
        )


class TestBody(unittest.TestCase):
    def body_of(self, length: str, body: bytes = b"") -> tuple[object, list]:
        sent: list[tuple[int, dict]] = []
        handler = handler_for("/", {"Content-Length": length}, body, sent)
        return handler._body(), [status for status, _ in sent]

    def test_an_oversized_or_malformed_length_is_refused_unread(self) -> None:
        for length, status in (
            (str(server.MAX_BODY_BYTES + 1), 413),
            ("many", 400),
            ("-1", 400),
        ):
            with self.subTest(length=length):
                self.assertEqual((None, [status]), self.body_of(length, b"{}"))

    def test_negative_control_a_body_within_the_cap_is_read(self) -> None:
        self.assertEqual((b"{}", []), self.body_of("2", b"{}"))


if __name__ == "__main__":
    unittest.main()
