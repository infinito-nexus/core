from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-semaphore"
ENTRYPOINT = ROLE / "files/shell/egress/entrypoint.sh"
NAMED_CALL = ROLE / "tests/integration/python/fixtures/named_call.sh"


class TestEgressEntrypoint(unittest.TestCase):
    def test_it_follows_both_logs_and_becomes_squid(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            for command in ("squid", "tail"):
                (Path(scratch) / command).symlink_to(NAMED_CALL)
            started = subprocess.Popen(
                ["sh", str(ENTRYPOINT), "-N", "-f", "/etc/squid/squid.conf"],
                stdout=subprocess.PIPE,
                env={
                    **os.environ,
                    "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                },
                text=True,
            )
            self.addCleanup(started.kill)
            printed, _ = started.communicate(timeout=60)
        self.assertEqual(started.returncode, 3)
        calls = dict(line.split(maxsplit=1) for line in printed.splitlines())
        self.assertEqual(
            calls.pop(str(started.pid)), "squid -N -f /etc/squid/squid.conf"
        )
        self.assertEqual(
            list(calls.values()),
            ["tail -F -q /var/log/squid/access.log /var/log/squid/cache.log"],
        )


if __name__ == "__main__":
    unittest.main()
