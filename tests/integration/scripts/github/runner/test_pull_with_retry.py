from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "runner" / "pull_with_retry.sh"
FIXTURES = Path(__file__).parent / "fixtures" / "pull_with_retry"
IMAGE = "registry.example/app:1"
LOGIN = "--login"
PASSWORD = "dummy-pass"
LOGIN_CALL = f"login ghcr.io --username robot --password-stdin password={PASSWORD}"
ALWAYS = 99
GET = 'Error response from daemon: Get "https://registry.example/v2/": '
TIMED_OUT = (
    f"{GET}net/http: request canceled while waiting for connection "
    "(Client.Timeout exceeded while awaiting headers)"
)
STATUS = "Error response from daemon: login attempt to https://registry.example/ "
TOKEN = 'Error response from daemon: Get "https://registry.example/token?account='
DENIED = f"{GET}denied: denied"
TRANSPORT_FAULTS = (
    TIMED_OUT,
    f"{GET}context deadline exceeded",
    f"{GET}dial tcp: lookup registry.example: no such host",
    f"{GET}dial tcp: lookup registry.example on 127.0.0.53:53: server misbehaving",
    f"{GET}dial tcp 192.0.2.1:443: connect: connection refused",
    f"{GET}dial tcp 192.0.2.1:443: connect: connection timed out",
    f"{GET}dial tcp 192.0.2.1:443: connect: network is unreachable",
    f"{GET}dial tcp 192.0.2.1:443: connect: no route to host",
    f"{GET}dial tcp 192.0.2.1:443: i/o timeout",
    f"{GET}net/http: TLS handshake timeout",
    f"{GET}read tcp 192.0.2.2:5->192.0.2.1:443: read: connection reset by peer",
    f"{GET}EOF",
    f"{GET}http2: client connection lost",
    f"{GET}http2: server sent GOAWAY and closed the connection",
    f"{GET}stream error: stream ID 1; INTERNAL_ERROR; received from peer",
    f"{GET}use of closed network connection",
    f"{GET}http: server closed idle connection",
    f"{GET}received unexpected HTTP status: 502 Bad Gateway",
    f"{STATUS}failed with status: 503 Service Unavailable",
)
REFUSALS = (
    DENIED,
    f"{GET}unauthorized: authentication required",
    f"{STATUS}failed with status: 401 Unauthorized",
    f'{TOKEN}timeout-robot": denied: denied',
    f"{GET}toomanyrequests: too many failed login attempts",
    "error storing credentials - err: exit status 1",
)


class TestPullWithRetry(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in "docker", "sleep":
            (self.root / name).symlink_to(FIXTURES / f"{name}.sh")
        self.calls = self.root / "calls"
        self.sleeps = self.root / "sleeps"

    def run_script(
        self, *args: str, failures: int, error: str
    ) -> subprocess.CompletedProcess[str]:
        """Run the script against a ``docker`` that fails its first calls.

        Args:
            args: the script's arguments.
            failures: how many calls fail before one works.
            error: what ``docker`` prints on a failed call.

        Returns:
            The finished process.
        """
        self.calls.write_text("")
        self.sleeps.write_text("")
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("BASH_ENV", "MAX_ATTEMPTS", "RETRY_DELAY_SECONDS")
        } | {
            "GHCR_TOKEN": PASSWORD,
            "GHCR_USER": "robot",
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "STUB_CALLS": str(self.calls),
            "STUB_ERROR": error,
            "STUB_FAILURES": str(failures),
            "STUB_SLEEPS": str(self.sleeps),
        }
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def lines(self, log: Path) -> list[str]:
        return log.read_text().splitlines()  # nocheck: cache-read  stub log

    def test_a_sign_in_that_times_out_twice_works_on_the_third_try(self) -> None:
        done = self.run_script(LOGIN, failures=2, error=TIMED_OUT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(self.calls), [LOGIN_CALL] * 3)
        self.assertEqual(self.lines(self.sleeps), ["20", "20"])
        for attempt in 1, 2:
            self.assertIn(
                f"Attempt {attempt}/7 failed: {TIMED_OUT}. Retrying in 20s...",
                done.stdout,
            )
        self.assertIn("attempt 3/7", done.stdout)

    def test_a_sign_in_that_always_times_out_fails_after_the_last_try(self) -> None:
        done = self.run_script(LOGIN, failures=ALWAYS, error=TIMED_OUT)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(self.lines(self.calls)), 7)
        self.assertEqual(len(self.lines(self.sleeps)), 6)
        self.assertIn(f"after 7 attempts: {TIMED_OUT}", done.stderr)

    def test_a_refused_sign_in_stops_at_once_and_says_so(self) -> None:
        for error in REFUSALS:
            with self.subTest(error=error):
                done = self.run_script(LOGIN, failures=ALWAYS, error=error)
                self.assertEqual(done.returncode, 1)
                self.assertEqual(self.lines(self.calls), [LOGIN_CALL])
                self.assertEqual(self.lines(self.sleeps), [])
                self.assertIn("refused", done.stderr)
                self.assertIn(error, done.stderr)

    def test_every_transport_fault_of_a_sign_in_is_tried_again(self) -> None:
        for error in TRANSPORT_FAULTS:
            with self.subTest(error=error):
                done = self.run_script(LOGIN, failures=1, error=error)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(len(self.lines(self.calls)), 2)

    def test_the_password_never_reaches_the_log(self) -> None:
        for error in TIMED_OUT, DENIED:
            with self.subTest(error=error):
                done = self.run_script(LOGIN, failures=ALWAYS, error=error)
                self.assertNotIn(PASSWORD, done.stdout + done.stderr)

    def test_a_pull_that_fails_twice_works_on_the_third_try(self) -> None:
        done = self.run_script(IMAGE, failures=2, error=TIMED_OUT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines(self.calls), [f"pull {IMAGE}"] * 3)
        self.assertIn(f"docker pull {IMAGE} worked on attempt 3/7.", done.stdout)

    def test_a_pull_that_always_fails_ends_after_the_last_try(self) -> None:
        done = self.run_script(IMAGE, failures=ALWAYS, error=TIMED_OUT)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(self.lines(self.calls)), 7)
        self.assertIn(f"docker pull {IMAGE} failed after 7 attempts.", done.stderr)


if __name__ == "__main__":
    unittest.main()
