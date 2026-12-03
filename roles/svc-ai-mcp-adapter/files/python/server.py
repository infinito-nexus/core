"""
Environment:
    ADAPTER_CONTRACT:            the rendered contract JSON.
    ADAPTER_AUTH_MODE:           ``oidc`` accepts the Keycloak access tokens
                                 :mod:`oidc` verifies; ``bearer`` accepts the
                                 agent bearers below instead. Both accept the
                                 consumer bearers of ``ADAPTER_CLIENTS``.
    ADAPTER_OIDC_ISSUER:         realm issuer, ``oidc`` mode.
    ADAPTER_OIDC_JWKS_URL:       realm key set endpoint, ``oidc`` mode.
    ADAPTER_OIDC_AUDIENCE:       this adapter's own audience, which a token
                                 MUST name, ``oidc`` mode.
    ADAPTER_OIDC_AZP:            JSON list of clients a token MAY be issued
                                 to, ``oidc`` mode.
    ADAPTER_OIDC_AGENTS:         JSON object, agent client to the one account
                                 it speaks for, ``oidc`` mode.
    ADAPTER_OIDC_GROUP:          group path every caller's token MUST list,
                                 ``oidc`` mode.
    ADAPTER_OIDC_GROUPS_CLAIM:   claim carrying the caller's group paths,
                                 ``oidc`` mode.
    ADAPTER_BEARER:              the provider's own bearer; it authenticates
                                 nobody and only keys ``auth.consumer_bearer``.
    ADAPTER_CLIENTS:             JSON list of the client application ids that
                                 MAY present their derived consumer bearer.
    ADAPTER_AGENT_TOKENS:       JSON object, agent account to its own bearer,
                                 ``bearer`` mode: a caller naming an agent in
                                 X-Infinito-Agent MUST present that bearer.
    ADAPTER_AGENT_POLICIES:      JSON object, agent account to its compiled
                                 firewall ``mcp_policy``.
    ADAPTER_UPSTREAM_KEY:        credential this adapter presents to the provider.
    ADAPTER_UPSTREAM_AUTH_HEADER: header carrying it, default ``Authorization``.
    ADAPTER_UPSTREAM_AUTH_FORMAT: template for its value, default ``Bearer {key}``.
    ADAPTER_UPSTREAM_PATH_KEY:   secret URL segment for a provider that keys its
                                 endpoint by path instead of by header.
    ADAPTER_UPSTREAM_PATH_SUFFIX: segment trailing that key, e.g. ``sse``.
    ADAPTER_PORT:                port to listen on.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import auth
import firewall
import oidc
import passthrough
import policy
import sse

PROTOCOL_VERSION = "2025-06-18"
ENDPOINT = "/mcp"
HEALTH = "/health"

RAW_CONTRACT = os.environ.get("ADAPTER_CONTRACT", "")
UPSTREAM_IS_MCP = passthrough.declares_mcp_upstream(RAW_CONTRACT)
CONTRACT = (
    passthrough.load_mcp_contract(RAW_CONTRACT)
    if UPSTREAM_IS_MCP
    else policy.load_contract(RAW_CONTRACT)
)
UPSTREAM_TRANSPORT = (
    passthrough.upstream_transport(CONTRACT)
    if UPSTREAM_IS_MCP
    else passthrough.TRANSPORT_STREAMABLE
)
AUTH_MODE_OIDC = "oidc"
AUTH_MODE_BEARER = "bearer"
AUTH_MODE = os.environ["ADAPTER_AUTH_MODE"]
if AUTH_MODE not in (AUTH_MODE_OIDC, AUTH_MODE_BEARER):
    raise ValueError(f"ADAPTER_AUTH_MODE {AUTH_MODE!r} is neither oidc nor bearer")
VERIFIER = None
GROUP = ""
GROUPS_CLAIM = ""
AGENT_TOKENS = {}
if AUTH_MODE == AUTH_MODE_OIDC:
    VERIFIER = oidc.from_environment(os.environ, "ADAPTER_OIDC")
    GROUP = os.environ["ADAPTER_OIDC_GROUP"]
    GROUPS_CLAIM = os.environ["ADAPTER_OIDC_GROUPS_CLAIM"]
    if not GROUP or not GROUPS_CLAIM:
        raise ValueError(
            "ADAPTER_OIDC_GROUP and ADAPTER_OIDC_GROUPS_CLAIM are required"
        )
else:
    AGENT_TOKENS = json.loads(os.environ.get("ADAPTER_AGENT_TOKENS") or "{}")
BEARER = os.environ.get("ADAPTER_BEARER", "")
CLIENTS = json.loads(os.environ.get("ADAPTER_CLIENTS") or "[]")
if not isinstance(CLIENTS, list) or not all(
    isinstance(client, str) and client for client in CLIENTS
):
    raise ValueError("ADAPTER_CLIENTS is not a JSON list of application ids")
AGENT_POLICIES = json.loads(os.environ.get("ADAPTER_AGENT_POLICIES") or "{}")
AGENT_HEADER = "X-Infinito-Agent"
UPSTREAM_KEY = os.environ.get("ADAPTER_UPSTREAM_KEY", "")
UPSTREAM_AUTH_HEADER = os.environ.get("ADAPTER_UPSTREAM_AUTH_HEADER") or "Authorization"
UPSTREAM_AUTH_FORMAT = os.environ.get("ADAPTER_UPSTREAM_AUTH_FORMAT") or "Bearer {key}"
UPSTREAM_URL = policy.upstream_url(
    CONTRACT["upstream_url"],
    os.environ.get("ADAPTER_UPSTREAM_PATH_KEY", ""),
    os.environ.get("ADAPTER_UPSTREAM_PATH_SUFFIX", ""),
)
UPSTREAM_HOST = policy.upstream_host(CONTRACT)
PORT = int(os.environ["ADAPTER_PORT"])

policy.assert_no_drift(CONTRACT)

IN_FLIGHT = threading.BoundedSemaphore(CONTRACT["limits"]["concurrent_requests"])


NoRedirect = sse.NoRedirect
OPENER = urllib.request.build_opener(NoRedirect)


def log(event):
    """Emit one audit record as a single JSON line.

    Args:
        event: the record from ``policy.audit_event``.
    """
    sys.stdout.write(json.dumps(event, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def upstream_headers():
    """
    Returns:
        ``Host`` when the contract declares ``upstream_host``, then the
        credential header when ``ADAPTER_UPSTREAM_KEY`` is set, in that order.
    """
    headers = {}
    if UPSTREAM_HOST:
        headers["Host"] = UPSTREAM_HOST
    if UPSTREAM_KEY:
        headers[UPSTREAM_AUTH_HEADER] = UPSTREAM_AUTH_FORMAT.format(key=UPSTREAM_KEY)
    return headers


def add_upstream_headers(request):
    """
    Args:
        request: the ``urllib.request.Request`` that receives
            :func:`upstream_headers`.
    """
    for name, value in upstream_headers().items():
        request.add_header(name, value)


def call_upstream(method, path, arguments):
    """Return the upstream response body for one authorised tool call.

    Args:
        method: HTTP method from the contract.
        path: upstream path from the contract.
        arguments: client arguments, substituted into ``{placeholders}``.
    """
    resolved = path
    query = {}
    for key, value in (arguments or {}).items():
        placeholder = "{" + key + "}"
        if placeholder in resolved:
            resolved = resolved.replace(
                placeholder, urllib.parse.quote(str(value), safe="")
            )
        else:
            query[key] = value
    if query:
        resolved = f"{resolved}?{urllib.parse.urlencode(query)}"

    request = urllib.request.Request(  # noqa: S310 - fixed http:// base from the contract, no user-supplied scheme
        f"{UPSTREAM_URL}{resolved}", method=method
    )
    request.add_header("Accept", "application/json")
    add_upstream_headers(request)

    with OPENER.open(
        request, timeout=CONTRACT["limits"]["timeout_seconds"]
    ) as response:
        body = response.read(CONTRACT["limits"]["response_bytes"] + 1)

    if len(body) > CONTRACT["limits"]["response_bytes"]:
        raise ValueError("response_too_large")

    parsed = json.loads(body or b"null")
    if isinstance(parsed, list):
        return policy.truncate_results(CONTRACT, parsed)
    return parsed


UPSTREAM_SESSION = {"id": "", "ready": False}
SSE = {"session": None}
SESSION_HEADER = "Mcp-Session-Id"


def post_upstream(envelope):
    """Return ``(parsed, status)`` of one JSON-RPC POST to the upstream.

    Args:
        envelope: the JSON-RPC request object to send.
    """
    request = urllib.request.Request(  # noqa: S310 - fixed http:// base from the contract, no user-supplied scheme
        UPSTREAM_URL,
        data=json.dumps(envelope).encode(),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json, text/event-stream")
    request.add_header("MCP-Protocol-Version", PROTOCOL_VERSION)
    if UPSTREAM_SESSION["id"]:
        request.add_header(SESSION_HEADER, UPSTREAM_SESSION["id"])
    add_upstream_headers(request)

    with OPENER.open(
        request, timeout=CONTRACT["limits"]["timeout_seconds"]
    ) as response:
        body = response.read(CONTRACT["limits"]["response_bytes"] + 1)
        content_type = response.headers.get("Content-Type", "")
        session = response.headers.get(SESSION_HEADER)
        status = response.status

    if session:
        UPSTREAM_SESSION["id"] = session
    if len(body) > CONTRACT["limits"]["response_bytes"]:
        raise ValueError("response_too_large")
    return passthrough.decode_jsonrpc(body, content_type), status


def sse_session():
    """Return the open SSE session, opening it on first use.

    The stream is the response channel, so it stays open for the life of the
    adapter rather than being reopened per call.
    """
    if SSE["session"] is None:
        SSE["session"] = sse.SseSession(
            UPSTREAM_URL,
            headers=upstream_headers(),
            timeout=CONTRACT["limits"]["timeout_seconds"],
        ).open()
    return SSE["session"]


def exchange(envelope):
    """Return ``(parsed, status)`` of one JSON-RPC exchange with the upstream.

    Args:
        envelope: the JSON-RPC request object to send.

    Classic SSE carries the response on a stream the adapter already holds
    open, so it reports the status the caller compares against rather than one
    a POST returned.
    """
    if UPSTREAM_TRANSPORT != passthrough.TRANSPORT_SSE:
        return post_upstream(envelope)

    session = sse_session()
    if "id" not in envelope:
        session.notify(envelope["method"], envelope.get("params"))
        return None, 202
    return (
        session.call(envelope["method"], envelope.get("params"), envelope["id"]),
        200,
    )


def handshake_upstream():
    if UPSTREAM_SESSION["ready"]:
        return
    parsed, _ = exchange(
        {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "infinito-mcp-adapter", "version": "1"},
            },
        }
    )
    if isinstance(parsed, dict) and parsed.get("error"):
        raise ValueError(f"upstream_error: initialize {str(parsed['error'])[:160]}")
    exchange({"jsonrpc": "2.0", "method": "notifications/initialized"})
    UPSTREAM_SESSION["ready"] = True


def call_upstream_mcp(name, arguments):
    """Return the result of one ``tools/call`` against an MCP upstream.

    Args:
        name: the tool name, already authorised against the contract.
        arguments: client arguments, forwarded unchanged.
    """
    handshake_upstream()
    envelope = {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    }
    try:
        parsed, status = exchange(envelope)
    except (urllib.error.HTTPError, sse.SseError):
        UPSTREAM_SESSION["ready"] = False
        UPSTREAM_SESSION["id"] = ""
        SSE["session"] = None
        handshake_upstream()
        parsed, status = exchange(envelope)

    if isinstance(parsed, dict) and parsed.get("error"):
        raise passthrough.UpstreamError(
            f"upstream_error: {str(parsed['error'])[:200]}", status=status
        )
    return parsed.get("result") if isinstance(parsed, dict) else None


def tool_descriptors():
    return [
        {
            "name": name,
            "description": CONTRACT["tools"][name].get("description", name),
            "inputSchema": CONTRACT["tools"][name].get(
                "input_schema", {"type": "object", "properties": {}}
            ),
        }
        for name in policy.listed_tools(CONTRACT)
    ]


def dispatch(request, consumer, correlation_id):
    """Return the JSON-RPC result for one MCP request.

    Args:
        request: the decoded JSON-RPC request object.
        consumer: the calling client's application id, for the audit record.
        correlation_id: identifier tying the audit record to this request.
    """
    method = request.get("method")

    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": CONTRACT["provider"], "version": "1"},
        }

    if method == "tools/list":
        return {"tools": tool_descriptors()}

    if method != "tools/call":
        raise LookupError(f"unsupported method {method!r}")

    params = request.get("params") or {}
    name = str(params.get("name") or "")
    arguments = params.get("arguments") or {}
    if UPSTREAM_IS_MCP:
        tool = passthrough.authorize_mcp_call(CONTRACT, name, arguments)
    else:
        upstream_method, path = policy.authorize_call(CONTRACT, name, arguments)

    started = time.monotonic()
    try:
        payload = (
            call_upstream_mcp(tool, arguments)
            if UPSTREAM_IS_MCP
            else call_upstream(upstream_method, path, arguments)
        )
    except Exception:
        log(
            policy.audit_event(
                CONTRACT,
                consumer,
                name,
                "upstream_error",
                int((time.monotonic() - started) * 1000),
                correlation_id,
            )
        )
        raise

    log(
        policy.audit_event(
            CONTRACT,
            consumer,
            name,
            "ok",
            int((time.monotonic() - started) * 1000),
            correlation_id,
        )
    )
    return {
        "content": [
            {"type": "text", "text": json.dumps(payload, separators=(",", ":"))}
        ],
        "isError": False,
    }


class GroupRequiredError(Exception):
    """A verified caller whose token does not list ``ADAPTER_OIDC_GROUP``."""


def authenticate(headers):
    """Return ``(consumer, agent)`` of a caller, or refuse it.

    Args:
        headers: the request headers.

    A consumer of ``ADAPTER_CLIENTS`` presenting its derived bearer is that
    consumer in both modes, never an agent; the provider's own bearer is no
    credential. Otherwise, in ``oidc`` mode the caller is the verified token's
    ``preferred_username``, its token MUST list ``ADAPTER_OIDC_GROUP``, and it
    is an agent exactly when the token was issued to a client of
    ``ADAPTER_OIDC_AGENTS``, so ``X-Infinito-Agent`` is ignored. In ``bearer``
    mode a caller naming an agent MUST present that agent's own bearer.
    """
    authorization = headers.get("Authorization", "")
    agent = "" if VERIFIER is not None else headers.get(AGENT_HEADER, "")
    if not agent:
        try:
            return auth.authorize_consumer(BEARER, CLIENTS, authorization), ""
        except PermissionError:
            if VERIFIER is None:
                raise
    if VERIFIER is not None:
        claims = VERIFIER.verify(oidc.bearer(authorization))
        username = str(claims.get(oidc.USERNAME_CLAIM) or "")
        if not username:
            raise oidc.RefusedError(f"{oidc.BEARER_ERROR}: no username")
        if not oidc.holds_group(claims, GROUP, GROUPS_CLAIM):
            raise GroupRequiredError(GROUP)
        is_agent = VERIFIER.is_agent(str(claims.get("azp") or ""))
        return username, username if is_agent else ""
    auth.authorize_agent(AGENT_TOKENS, agent, authorization)
    return agent, agent


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        """Silence the default access log; the audit record is the log."""

    def _respond(self, status, payload):
        body = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _accept(self):
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if self.path == HEALTH:
            self._respond(200, {"status": "ok", "provider": CONTRACT["provider"]})
            return
        self._respond(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != ENDPOINT:
            self._respond(404, {"error": "not_found"})
            return

        try:
            consumer, agent = authenticate(self.headers)
        except PermissionError:
            self._respond(401, {"error": auth.DENY_UNAUTHENTICATED})
            return
        except GroupRequiredError:
            self._respond(403, {"error": "rbac_group_required"})
            return
        except oidc.UnavailableError:
            self._respond(503, {"error": "key_set_unavailable"})
            return

        length = policy.request_length(self.headers.get("Content-Length"))
        if length < 0:
            self._respond(400, {"error": "invalid_content_length"})
            return
        if length > CONTRACT["limits"]["request_bytes"]:
            self._respond(413, {"error": policy.DENY_REQUEST_TOO_LARGE})
            return

        try:
            request = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._respond(400, {"error": "invalid_json"})
            return

        correlation_id = self.headers.get("X-Correlation-Id") or str(uuid.uuid4())

        if "id" not in request:
            self._accept()
            return

        if not IN_FLIGHT.acquire(blocking=False):
            self._respond(
                503,
                {
                    "jsonrpc": "2.0",
                    "id": request.get("id"),
                    "error": {"code": -32000, "message": policy.DENY_TOO_MANY_REQUESTS},
                },
            )
            return

        try:
            if agent:
                firewall.authorize_request(CONTRACT, AGENT_POLICIES, request, agent)
            result = dispatch(request, consumer, correlation_id)
        except PermissionError as error:
            log(policy.refusal(CONTRACT, consumer, request, error, correlation_id))
            self._respond(
                403,
                {
                    "jsonrpc": "2.0",
                    "id": request.get("id"),
                    "error": {"code": -32600, "message": str(error)},
                },
            )
            return
        except LookupError as error:
            self._respond(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": request.get("id"),
                    "error": {"code": -32601, "message": str(error)},
                },
            )
            return
        except Exception as error:
            self._respond(
                502,
                {
                    "jsonrpc": "2.0",
                    "id": request.get("id"),
                    "error": {
                        "code": -32000,
                        "message": "upstream_error",
                        "data": {"upstream_status": passthrough.upstream_status(error)},
                    },
                },
            )
            return
        finally:
            IN_FLIGHT.release()

        self._respond(
            200, {"jsonrpc": "2.0", "id": request.get("id"), "result": result}
        )


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)  # noqa: S104 - container-internal listener, reached only through its own network
    server.serve_forever()


if __name__ == "__main__":
    main()
