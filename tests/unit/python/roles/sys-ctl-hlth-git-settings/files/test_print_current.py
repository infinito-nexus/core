import contextlib
import io
import json
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ._github_state import (
    EXPECTED,
    FakeApi,
    git_github,
    parse_yaml,
    responses,
    script,
)


class StubApi:
    def __init__(self, values):
        def handler(*args):
            return _StubHandler(values, *args)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _StubHandler(BaseHTTPRequestHandler):
    def __init__(self, values, *args):
        self.values = values
        super().__init__(*args)

    def do_GET(self):
        value = (
            self.values[self.path]
            if self.path in self.values
            else script.CheckError("missing")
        )
        status, payload = (
            (404, {"message": "Not Found"})
            if value is None or isinstance(value, script.CheckError)
            else (200, value)
        )
        if isinstance(value, script.CheckError) and str(value) == "rate limit":
            status, payload = 403, {"message": "API rate limit exceeded"}
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestPrintCurrent(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "token").write_text("token\n", encoding="utf-8")
        (self.tmp / "expected.json").write_text(json.dumps(EXPECTED), encoding="utf-8")

    def print_current(self, values):
        stub = StubApi(values)
        self.addCleanup(stub.close)
        argv = [
            "script",
            "--provider",
            "github",
            "--api-url",
            stub.url,
            "--token-file",
            str(self.tmp / "token"),
            "--plain-http-host",
            "127.0.0.1",
            "--expected",
            str(self.tmp / "expected.json"),
            "--timeout",
            "5",
            "--print-current",
        ]
        out = io.StringIO()
        with unittest.mock.patch("sys.argv", argv), contextlib.redirect_stdout(out):
            script.main()
        return out.getvalue()

    def test_prints_the_current_state_as_expected_file_yaml(self):
        printed = self.print_current(responses())
        self.assertTrue(printed.startswith("---\n"))
        state = parse_yaml(printed)
        repo = state["repositories"]["r"]
        self.assertEqual(state["organization"], "o")
        self.assertEqual(state["owners"], ["alice"])
        self.assertEqual(
            repo["branch_protection"],
            EXPECTED["repositories"]["r"]["branch_protection"],
        )
        self.assertEqual(
            repo["deploy_keys"], [{"id": 7, "title": "deploy", "read_only": True}]
        )
        self.assertEqual(
            repo["actions"],
            {
                "enabled": True,
                "allowed_actions": "all",
                "default_workflow_permissions": "read",
            },
        )
        self.assertEqual(
            repo["pull_request_target"],
            [".github/workflows/entry-cancel-superseded.yml"],
        )
        self.assertEqual(repo["open_dependabot_alerts"], 0)

    def test_printed_state_has_no_drift_against_itself(self):
        values = responses(
            **{"/repos/o/r/collaborators?affiliation=direct&per_page=100": []}
        )
        state = parse_yaml(self.print_current(values))
        self.assertEqual(state["repositories"]["r"]["collaborators"], {})
        self.assertEqual(
            script.run(FakeApi(values), git_github, state),
            [
                {
                    "gs_kind": "run",
                    "gs_provider": "github",
                    "gs_scope": "o",
                    "gs_drift": "0",
                    "gs_errors": "0",
                    "gs_unsupported": "0",
                }
            ],
        )

    def test_failed_read_prints_nothing_and_exits(self):
        with self.assertRaises(SystemExit) as raised:
            self.print_current(
                responses(
                    **{
                        "/repos/o/r/collaborators?affiliation=direct&per_page=100": script.CheckError(
                            "rate limit"
                        )
                    }
                )
            )
        self.assertIn(
            "o/r collaborators: HTTP 403: rate limit exceeded", str(raised.exception)
        )

    def test_tag_required_without_print_current(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            script.parse_args(
                [
                    "--provider",
                    "github",
                    "--api-url",
                    "u",
                    "--token-file",
                    "t",
                    "--expected",
                    "e",
                    "--timeout",
                    "1",
                ]
            )


if __name__ == "__main__":
    unittest.main()
