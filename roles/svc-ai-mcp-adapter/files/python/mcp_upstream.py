from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from typing import NamedTuple

import passthrough
import sse

PROTOCOL_VERSION = "2025-06-18"
SESSION_HEADER = "Mcp-Session-Id"
EXPIRED_SESSION_STATUSES = (400, 404)


class Endpoint(NamedTuple):
    """
    Args:
        url: the upstream MCP endpoint.
        transport: ``passthrough.TRANSPORT_SSE`` or
            ``passthrough.TRANSPORT_STREAMABLE``.
    """

    url: str
    transport: str


class McpUpstream:
    """
    Args:
        endpoint: the upstream's :class:`Endpoint`.
        limits: the contract's ``limits``.
        opener: performs every POST to the upstream.
        headers: returns the headers every upstream request carries.
    """

    def __init__(self, endpoint, limits, opener, headers):
        self.url = endpoint.url
        self.transport = endpoint.transport
        self.limits = limits
        self.opener = opener
        self.headers = headers
        self.session_id = ""
        self.ready = False
        self.stream = None

    def post(self, envelope):
        """Return ``(parsed, status)`` of one JSON-RPC POST to the upstream.

        Args:
            envelope: the JSON-RPC request object to send.
        """
        request = urllib.request.Request(  # noqa: S310 - fixed http:// base from the contract, no user-supplied scheme
            self.url,
            data=json.dumps(envelope).encode(),
            method="POST",
        )
        request.add_header("Content-Type", "application/json")
        request.add_header("Accept", "application/json, text/event-stream")
        request.add_header("MCP-Protocol-Version", PROTOCOL_VERSION)
        if self.session_id:
            request.add_header(SESSION_HEADER, self.session_id)
        for name, value in self.headers().items():
            request.add_header(name, value)

        with self.opener.open(
            request, timeout=self.limits["timeout_seconds"]
        ) as response:
            body = response.read(self.limits["response_bytes"] + 1)
            content_type = response.headers.get("Content-Type", "")
            session = response.headers.get(SESSION_HEADER)
            status = response.status

        if session:
            self.session_id = session
        if len(body) > self.limits["response_bytes"]:
            raise ValueError("response_too_large")
        return passthrough.decode_jsonrpc(body, content_type), status

    def sse_session(self):
        """Return the open SSE session, opening it on first use.

        The stream is the response channel, so it stays open for the life of
        the adapter rather than being reopened per call.
        """
        if self.stream is None:
            self.stream = sse.SseSession(
                self.url,
                headers=self.headers(),
                timeout=self.limits["timeout_seconds"],
            ).open()
        return self.stream

    def exchange(self, envelope):
        """Return ``(parsed, status)`` of one JSON-RPC exchange with the upstream.

        Args:
            envelope: the JSON-RPC request object to send.

        Classic SSE carries the response on a stream the adapter already holds
        open, so it reports the status the caller compares against rather than
        one a POST returned.
        """
        if self.transport != passthrough.TRANSPORT_SSE:
            return self.post(envelope)

        session = self.sse_session()
        if "id" not in envelope:
            session.notify(envelope["method"], envelope.get("params"))
            return None, 202
        return (
            session.call(envelope["method"], envelope.get("params"), envelope["id"]),
            200,
        )

    def handshake(self):
        if self.ready:
            return
        parsed, _ = self.exchange(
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
        self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.ready = True

    def forget_session(self):
        self.ready = False
        self.session_id = ""
        self.stream = None

    def call_tool(self, name, arguments):
        """
        Args:
            name: the tool name, already authorised against the contract.
            arguments: client arguments, forwarded unchanged.

        Returns:
            The upstream's ``result``, or None when its reply is no object.
        """
        self.handshake()
        envelope = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        try:
            parsed, status = self.exchange(envelope)
        except sse.SseError:
            self.forget_session()
            raise
        except urllib.error.HTTPError as error:
            self.forget_session()
            if error.code not in EXPIRED_SESSION_STATUSES:
                raise
            self.handshake()
            parsed, status = self.exchange(envelope)

        if isinstance(parsed, dict) and parsed.get("error"):
            raise passthrough.UpstreamError(
                f"upstream_error: {str(parsed['error'])[:200]}", status=status
            )
        return parsed.get("result") if isinstance(parsed, dict) else None
