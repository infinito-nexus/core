import importlib.util
import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SOURCE = (
    PROJECT_ROOT / "roles" / "dsk-mcp-remote" / "files" / "python" / "mcp" / "call.py"
)
SPEC = importlib.util.spec_from_file_location("mcp_call", SOURCE)
client = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(client)

BEARER = "fixture-only-bearer-0123456789"
URL = "https://mirofish.example.org/mcp"
SESSION = "session-fixture"
TOOL = {"name": "predict", "inputSchema": {"type": "object"}}


class FakeResponse:
    """Minimal ``urlopen`` response.

    Args:
        body: response text.
        headers: response headers.
    """

    def __init__(self, body, headers):
        self.body = body
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body.encode()


def _json(message):
    return FakeResponse(json.dumps(message), {"Content-Type": "application/json"})


def _event_stream(message):
    body = f"event: message\ndata: {json.dumps(message)}\n\n"
    return FakeResponse(body, {"Content-Type": "text/event-stream"})


class FakeServer:
    """Answers JSON-RPC requests the way a streamable HTTP MCP server does.

    Args:
        results: mapping of method name to a list of results, served in order.
        stream: answer requests with text/event-stream instead of JSON.
        error: JSON-RPC error returned for tools/call.
    """

    def __init__(self, results, stream=False, error=None):
        self.results = {method: list(items) for method, items in results.items()}
        self.stream = stream
        self.error = error
        self.requests = []

    def __call__(self, request, timeout):
        message = json.loads(request.data)
        self.requests.append((request, message))
        if "id" not in message:
            return FakeResponse("", {})
        if message["method"] == "initialize":
            response = _json(
                {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {"protocolVersion": "2025-03-26"},
                }
            )
            response.headers["Mcp-Session-Id"] = SESSION
            return response
        if self.error and message["method"] == "tools/call":
            return _json({"jsonrpc": "2.0", "id": message["id"], "error": self.error})
        reply = {
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": self.results[message["method"]].pop(0),
        }
        return _event_stream(reply) if self.stream else _json(reply)

    def methods(self):
        return [message.get("method") for _request, message in self.requests]


class McpCallTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(directory.cleanup)
        self.credential = Path(directory.name) / "mirofish.json"
        self.credential.write_text(json.dumps({"url": URL, "bearer": BEARER}))

    def _main(self, server, *argv):
        opener = unittest.mock.Mock(side_effect=server)
        with (
            unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as stdout,
            unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as stderr,
        ):
            status = client.main([str(self.credential), *argv], opener)
        self.stderr = stderr.getvalue()
        return status, stdout.getvalue()

    def test_list_initializes_then_lists_the_tools(self):
        server = FakeServer({"tools/list": [{"tools": [TOOL]}]})
        status, output = self._main(server, "list")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output), {"tools": [TOOL]})
        self.assertEqual(
            server.methods(), ["initialize", "notifications/initialized", "tools/list"]
        )

    def test_every_request_sends_the_bearer(self):
        server = FakeServer({"tools/list": [{"tools": []}]})
        self._main(server, "list")
        for request, _message in server.requests:
            self.assertEqual(request.get_header("Authorization"), f"Bearer {BEARER}")

    def test_requests_after_initialize_carry_session_and_protocol(self):
        server = FakeServer({"tools/list": [{"tools": []}]})
        self._main(server, "list")
        request, _message = server.requests[-1]
        self.assertEqual(request.get_header("Mcp-session-id"), SESSION)
        self.assertEqual(request.get_header("Mcp-protocol-version"), "2025-03-26")
        self.assertEqual(request.full_url, URL)

    def test_list_follows_the_cursor(self):
        server = FakeServer(
            {
                "tools/list": [
                    {"tools": [TOOL], "nextCursor": "page-2"},
                    {"tools": [TOOL]},
                ]
            }
        )
        _status, output = self._main(server, "list")
        self.assertEqual(len(json.loads(output)["tools"]), 2)
        self.assertEqual(server.requests[-1][1]["params"], {"cursor": "page-2"})

    def test_call_sends_the_tool_and_its_arguments(self):
        result = {"content": [{"type": "text", "text": "42"}], "isError": False}
        server = FakeServer({"tools/call": [result]})
        status, output = self._main(server, "call", "predict", '{"topic": "x"}')
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output), result)
        self.assertEqual(
            server.requests[-1][1]["params"],
            {"name": "predict", "arguments": {"topic": "x"}},
        )

    def test_call_reads_an_event_stream_answer(self):
        result = {"content": [{"type": "text", "text": "streamed"}]}
        server = FakeServer({"tools/call": [result]}, stream=True)
        _status, output = self._main(server, "call", "predict")
        self.assertEqual(json.loads(output), result)

    def test_tool_error_exits_one(self):
        result = {"content": [{"type": "text", "text": "bad"}], "isError": True}
        server = FakeServer({"tools/call": [result]})
        status, _output = self._main(server, "call", "predict")
        self.assertEqual(status, 1)

    def test_protocol_error_exits_one_without_the_bearer(self):
        server = FakeServer({}, error={"code": -32602, "message": "unknown tool"})
        status, output = self._main(server, "call", "missing")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("unknown tool", self.stderr)
        self.assertNotIn(BEARER, self.stderr)

    def test_arguments_must_be_an_object(self):
        server = FakeServer({})
        status, _output = self._main(server, "call", "predict", "[1]")
        self.assertEqual(status, 1)
        self.assertIn("JSON object", self.stderr)


if __name__ == "__main__":
    unittest.main()
