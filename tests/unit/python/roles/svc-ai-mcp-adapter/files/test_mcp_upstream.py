from __future__ import annotations

import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from .test_server_passthrough import load


class FakeSseSession:
    def __init__(self, *_args, **kwargs):
        self.headers = kwargs.get("headers") or {}
        self.calls = []
        self.notifications = []
        self.opened = 0

    def open(self):
        self.opened += 1
        return self

    def call(self, method, params=None, request_id=1):
        self.calls.append((method, params, request_id))
        return {"jsonrpc": "2.0", "id": request_id, "result": {"served": True}}

    def notify(self, method, params=None):
        self.notifications.append((method, params))


class TestSseUpstream(unittest.TestCase):
    def _sse_module(self):
        module = load(transport="sse")
        made = []

        def factory(*args, **kwargs):
            session = FakeSseSession(*args, **kwargs)
            made.append(session)
            return session

        return module, made, factory

    def test_a_declared_sse_upstream_is_driven_over_a_stream(self) -> None:
        module, made, factory = self._sse_module()

        def refuse(*_args, **_kwargs):
            raise AssertionError("an SSE upstream must not be reached by POST")

        with (
            patch.object(module.sse, "SseSession", factory),
            patch.object(module.OPENER, "open", refuse),
        ):
            module.dispatch(
                {
                    "method": "tools/call",
                    "params": {"name": "read_post", "arguments": {"id": "7"}},
                },
                "consumer",
                "cid",
            )
        self.assertEqual(1, made[0].opened)
        self.assertIn("initialize", [call[0] for call in made[0].calls])
        self.assertIn("tools/call", [call[0] for call in made[0].calls])

    def test_the_initialized_notification_carries_no_id(self) -> None:
        module, made, factory = self._sse_module()
        with patch.object(module.sse, "SseSession", factory):
            module.MCP_UPSTREAM.handshake()
        self.assertEqual(
            [("notifications/initialized", None)],
            made[0].notifications,
            "a notification has no id, so awaiting a matching response would "
            "wait for something the protocol never sends",
        )

    def test_the_stream_is_opened_once_and_reused(self) -> None:
        module, made, factory = self._sse_module()
        with patch.object(module.sse, "SseSession", factory):
            module.MCP_UPSTREAM.handshake()
            module.MCP_UPSTREAM.exchange(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
            )
        self.assertEqual(1, len(made))

    def test_the_upstream_credential_rides_the_stream(self) -> None:
        module, made, factory = self._sse_module()
        with (
            patch.object(module.sse, "SseSession", factory),
            patch.object(module, "UPSTREAM_KEY", "upstream-secret"),
        ):
            module.MCP_UPSTREAM.handshake()
        self.assertEqual({"Authorization": "Bearer upstream-secret"}, made[0].headers)

    def test_an_upstream_without_a_declared_transport_is_reached_by_post(
        self,
    ) -> None:
        module = load()
        opener = FailingToolCalls(())
        module.MCP_UPSTREAM.opener = opener

        def refuse(*_args, **_kwargs):
            raise AssertionError("a streamable HTTP upstream must not open a stream")

        with patch.object(module.sse, "SseSession", refuse):
            module.MCP_UPSTREAM.call_tool("read_post", {"id": "7"})
        self.assertEqual(1, opener.tool_calls)

    def test_an_unknown_transport_is_refused_at_load(self) -> None:
        with self.assertRaises(Exception) as caught:
            load(transport="carrier-pigeon")
        self.assertIn("upstream_transport", str(caught.exception))


class Reply:
    def __init__(self, request_id):
        self.status = 200
        self.headers = {"Content-Type": "application/json"}
        body = {"jsonrpc": "2.0", "id": request_id, "result": {"ok": True}}
        self._body = json.dumps(body).encode()

    def read(self, size):
        return self._body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FailingToolCalls:
    def __init__(self, failures):
        self.failures = failures
        self.tool_calls = 0

    def open(self, request, timeout):
        envelope = json.loads(request.data)
        if envelope.get("method") != "tools/call":
            return Reply(envelope.get("id"))
        self.tool_calls += 1
        if self.tool_calls <= len(self.failures):
            raise self.failures[self.tool_calls - 1](request.full_url)
        return Reply(envelope["id"])


def http_error(status):
    return lambda url: urllib.error.HTTPError(url, status, "", {}, io.BytesIO())


def unreachable(_url):
    return urllib.error.URLError("connection refused")


class LostStream:
    def __init__(self, error):
        self.error = error
        self.tool_calls = 0
        self.closed = False

    def call(self, method, params, request_id):
        self.tool_calls += 1
        raise self.error(f"{method} got no response on the stream")

    def close(self):
        self.closed = True


def failing_upstream(*failures):
    upstream = load().MCP_UPSTREAM
    opener = FailingToolCalls(failures)
    upstream.opener = opener
    return upstream, opener


def call_once_failing(first_call_status):
    upstream, opener = failing_upstream(http_error(first_call_status))
    try:
        result = upstream.call_tool("read_post", {"id": "7"})
    except urllib.error.HTTPError as error:
        result = error.code
    return result, opener.tool_calls


class TestCallToolRetry(unittest.TestCase):
    def test_a_lost_stream_response_is_raised_once_and_the_stream_reopened(
        self,
    ) -> None:
        module = load(transport="sse")
        upstream = module.MCP_UPSTREAM
        stream = LostStream(module.sse.SseError)
        upstream.stream, upstream.ready = stream, True
        with self.assertRaises(module.sse.SseError):
            upstream.call_tool("read_post", {"id": "7"})
        self.assertEqual(
            (1, None, False, True),
            (stream.tool_calls, upstream.stream, upstream.ready, stream.closed),
        )

    def test_a_lost_stream_during_the_handshake_is_dropped(self) -> None:
        module = load(transport="sse")
        upstream = module.MCP_UPSTREAM
        stream = LostStream(module.sse.SseError)
        upstream.stream, upstream.ready = stream, False
        with self.assertRaises(module.sse.SseError):
            upstream.call_tool("read_post", {"id": "7"})
        self.assertEqual((None, True), (upstream.stream, stream.closed))

    def test_an_expired_session_is_renewed_and_the_call_sent_again(self) -> None:
        for status in (400, 404):
            with self.subTest(status=status):
                self.assertEqual(({"ok": True}, 2), call_once_failing(status))

    def test_a_failed_call_is_never_sent_twice(self) -> None:
        for status in (500, 502, 504):
            with self.subTest(status=status):
                self.assertEqual((status, 1), call_once_failing(status))

    def test_a_failed_call_drops_the_session_for_the_next_call(self) -> None:
        for label, failures in {
            "an upstream error": (http_error(502),),
            "an unreachable upstream": (unreachable,),
            "a renewed session whose retry fails": (http_error(404), http_error(502)),
        }.items():
            with self.subTest(label):
                upstream, _ = failing_upstream(*failures)
                upstream.session_id, upstream.ready = "stale", True
                with self.assertRaises(urllib.error.URLError):
                    upstream.call_tool("read_post", {"id": "7"})
                self.assertEqual(("", False), (upstream.session_id, upstream.ready))


if __name__ == "__main__":
    unittest.main()
