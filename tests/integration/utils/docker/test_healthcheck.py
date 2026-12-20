import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.docker.healthcheck.probes import Tcp

_unit = importlib.import_module("tests.unit.python.utils.docker.test_healthcheck")

probe = _unit.probe

_MARKER = "/tmp/email_sent"


def run_probe(argv, *, msmtp_rc, curl_rc):
    """Execute a CMD-SHELL probe against stubbed msmtp and curl.

    Args:
        argv: the probe as returned by :func:`probe`.
        msmtp_rc: exit code the msmtp stub returns.
        curl_rc: exit code the curl stub returns.

    Returns:
        ``(exit_code, marker_written)`` for the probe as the container runs it.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stubs = root / "bin"
        stubs.mkdir()
        for name, rc in (("msmtp", msmtp_rc), ("curl", curl_rc)):
            stub = stubs / name
            stub.write_text(f"#!/bin/sh\ncat >/dev/null 2>&1\nexit {rc}\n")
            stub.chmod(0o755)
        marker = root / "email_sent"
        script = argv[1].replace(_MARKER, str(marker))
        completed = subprocess.run(
            ["bash", "-c", script],
            env={**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True,
            check=False,
        )
        return completed.returncode, marker.exists()


class TestOtherFlavors(unittest.TestCase):
    def test_the_request_stops_at_the_header_terminator(self):
        """A trailing LF makes uvicorn's h11 reader answer 400, not the handler."""
        with tempfile.TemporaryDirectory() as tmp:
            sent = Path(tmp) / "request"
            script = f"exec 3>{sent}\n{Tcp(port=80, path='health').request()}"
            subprocess.run(["bash", "-c", script], check=True)
            self.assertEqual(
                b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
                sent.read_bytes(),  # nocheck: cache-read - bash writes this file inside the test, so a cached read would answer with the previous run's bytes
            )

    def test_msmtp_curl_probe_behaviour(self):
        argv = probe(
            "msmtp_curl",
            port=80,
            email_enabled=True,
            domain="app.example",
            blackhole="void@example",
        )
        cases = (
            ("a refused mail leaves the app healthy and retryable", 69, 0, 0, False),
            ("an accepted mail marks itself sent", 0, 0, 0, True),
            ("a dead web server is unhealthy", 0, 1, 1, None),
        )
        for label, msmtp_rc, curl_rc, want_rc, want_marker in cases:
            with self.subTest(label):
                rc, marker = run_probe(argv, msmtp_rc=msmtp_rc, curl_rc=curl_rc)
                self.assertEqual(want_rc, rc)
                if want_marker is not None:
                    self.assertEqual(want_marker, marker)


if __name__ == "__main__":
    unittest.main()
