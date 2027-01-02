import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles" / "test-e2e-playwright" / "files" / "probe_onion.sh"
CURL_STUB = Path(__file__).parent / "fixtures" / "curl.sh"


class TestProbeOnion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="probe_onion_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = self.root / "calls"
        (self.root / "curl").symlink_to(CURL_STUB)

    def probe(self, code: str, exit_code: int = 0) -> int:
        """Run the probe against a ``curl`` stub.

        Args:
            code: the HTTP status the stub prints after it recorded its arguments.
            exit_code: the stub's exit code.

        Returns:
            The probe's exit code.
        """
        return subprocess.run(
            ["bash", str(SCRIPT), "127.0.0.1:9050", "x.onion", "120"],
            env={
                **os.environ,
                "PATH": f"{self.root}:{os.environ['PATH']}",
                "STUB_CALLS": str(self.calls),
                "STUB_CODE": code,
                "STUB_EXIT": str(exit_code),
            },
            capture_output=True,
            check=False,
        ).returncode

    def test_any_status_below_500_answers(self):
        for code in "200", "302", "401", "499":
            with self.subTest(code=code):
                self.assertEqual(self.probe(code), 0)

    def test_a_server_error_does_not_answer(self):
        for code in "500", "502", "503":
            with self.subTest(code=code):
                self.assertNotEqual(self.probe(code), 0)

    def test_a_failed_connection_does_not_answer(self):
        self.assertNotEqual(self.probe("000", 7), 0)

    def test_one_probe_goes_through_tor_without_following_redirects(self):
        self.probe("200")
        args = self.calls.read_text().splitlines()  # nocheck: cache-read
        self.assertEqual(args[args.index("--socks5-hostname") + 1], "127.0.0.1:9050")
        self.assertEqual(args[args.index("--max-time") + 1], "120")
        self.assertEqual(args[-1], "http://x.onion/")
        self.assertNotIn("-L", args)
        self.assertNotIn("--location", args)

    def test_each_probe_brings_its_own_socks_user(self):
        users = set()
        for _ in range(3):
            self.probe("200")
            args = self.calls.read_text().splitlines()  # nocheck: cache-read
            users.add(args[args.index("--proxy-user") + 1])
        self.assertEqual(len(users), 3)
