# covers: roles/web-app-jellyfin/** roles/svc-ai-mcp-adapter/files/python/** roles/test-e2e-cli/files/shared/mcp/contract.py tests/integration/infrastructure/kubernetes/_render.py
"""The MCP pod of Jellyfin holds the adapter and the contract check beside it."""

from __future__ import annotations

import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.modes import COMPOSE
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = "web-app-jellyfin"
ADAPTER = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python"
CHECK = PROJECT_ROOT / "roles/test-e2e-cli/files/shared/mcp/contract.py"
CLIENT = "web-app-probe"
KEY = "fixture-key"
START_SECONDS = 20


def peak(process: subprocess.Popen) -> int:
    """
    Args:
        process: a running program.

    Returns:
        The most memory it held so far, in bytes.
    """
    with Path(f"/proc/{process.pid}/status").open() as status:
        fields = dict(line.split(":", 1) for line in status)
    return int(fields["VmHWM"].removesuffix("kB\n")) * 1024


def bearer() -> str:
    """
    Returns:
        What the admitted client presents to the adapter.
    """
    spec = importlib.util.spec_from_file_location("adapter_auth", ADAPTER / "auth.py")
    auth = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auth)
    return f"Bearer {auth.consumer_bearer(KEY, CLIENT)}"


class _Jellyfin(BaseHTTPRequestHandler):
    answer: ClassVar[bytes] = b""
    checks: ClassVar[list[subprocess.Popen]] = []
    peaks: ClassVar[list[int]] = []

    def do_GET(self) -> None:
        self.peaks.append(peak(self.checks[-1]))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.answer)))
        self.end_headers()
        self.wfile.write(self.answer)

    def log_message(self, *_args: object) -> None:
        pass


@unittest.skipUnless(Path("/proc/self/status").is_file(), "Linux is required")
class TestMcpMemory(unittest.TestCase):
    def setUp(self) -> None:
        templar = _render._templar(ROLE, 0, COMPOSE)
        asked = _render.trust_as_template("{{ JELLYFIN_MCP_CONTRACT }}")
        self.contract: dict[str, Any] = dict(templar.template(asked))
        size = self.contract["limits"]["response_bytes"]
        _Jellyfin.answer = json.dumps(["x" * (size // 2)]).encode()
        jellyfin = ThreadingHTTPServer(("127.0.0.1", 0), _Jellyfin)
        jellyfin.daemon_threads = True
        threading.Thread(target=jellyfin.serve_forever, daemon=True).start()
        self.addCleanup(jellyfin.server_close)
        self.addCleanup(jellyfin.shutdown)
        self.contract["upstream_url"] = f"http://127.0.0.1:{jellyfin.server_port}"
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]

    def run_python(
        self, program: str, stdin: Any = None, **env: str
    ) -> subprocess.Popen:
        """
        Args:
            program: the file to run, or ``-`` for the one on stdin.
            stdin: the open file that holds it.
            env: the whole environment of the program.
        """
        process = subprocess.Popen(
            [sys.executable, "-S", program],
            stdin=stdin,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def adapter(self) -> subprocess.Popen:
        """
        Returns:
            The adapter, once it answers.
        """
        process = self.run_python(
            str(ADAPTER / "server.py"),
            ADAPTER_CONTRACT=json.dumps(self.contract),
            ADAPTER_BEARER=KEY,
            ADAPTER_CLIENTS=json.dumps([CLIENT]),
            ADAPTER_PORT=str(self.port),
        )
        until = time.monotonic() + START_SECONDS
        while time.monotonic() < until:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health").close()
            except OSError:
                time.sleep(0.05)
            else:
                return process
        raise AssertionError("the adapter does not answer")

    def test_the_limit_holds_the_adapter_and_the_check(self) -> None:
        adapter = self.adapter()
        with CHECK.open("rb") as program:
            check = self.run_python(
                "-",
                stdin=program,
                MCP_URL=f"http://127.0.0.1:{self.port}/mcp",
                MCP_TRANSPORT="streamable_http",
                MCP_AUTH_HEADER=bearer(),
                MCP_EXPECTED_TOOLS=json.dumps(sorted(self.contract["tools"])),
                MCP_READ_TOOL="jellyfin_get_playback_status",
            )
            _Jellyfin.checks.append(check)
            self.assertEqual(0, check.wait(START_SECONDS))
        needed = peak(adapter) + max(_Jellyfin.peaks)
        services = load_yaml(
            str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES)
        )
        limit = services["jellyfinmcp"]["mem_limit"]
        self.assertLess(needed, int(limit.removesuffix("m")) * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
