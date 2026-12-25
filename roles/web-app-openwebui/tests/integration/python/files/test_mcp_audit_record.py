"""Behaviour of mcp_audit_record.sh against a stub container command."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "web-app-openwebui"
    / "files"
    / "shell"
    / "mcp_audit_record.sh"
)
RECORD = '{"tool":"search","consumer":"web-app-openwebui"}'


class TestMcpAuditRecord(unittest.TestCase):
    def _run(
        self, stub: str, budget: int, swarm: str
    ) -> tuple[subprocess.CompletedProcess, float]:
        with tempfile.TemporaryDirectory() as tmp:
            container = Path(tmp) / "container"
            container.write_text(f"#!/usr/bin/env bash\n{stub}\n", encoding="utf-8")
            container.chmod(0o755)
            started = time.monotonic()
            done = subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    **os.environ,
                    "BASH_ENV": "",
                    "PATH": f"{tmp}:{os.environ['PATH']}",
                    "SINCE": "1",
                    "SERVICE": "mcp_adapter",
                    "SWARM": swarm,
                    "CONSUMER": "web-app-openwebui",
                    "BUDGET": str(budget),
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            return done, time.monotonic() - started

    def test_each_deploy_mode_reads_its_own_log(self) -> None:
        for swarm, verb in (("true", "service"), ("false", "logs")):
            with self.subTest(swarm=swarm):
                done, _ = self._run(
                    f"[ \"$1\" = {verb} ] && echo '{RECORD}'", budget=5, swarm=swarm
                )
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_record_of_another_consumer_fails_and_shows_the_last_log(self) -> None:
        done, _ = self._run(
            'echo \'{"consumer":"web-app-n8n"}\'', budget=5, swarm="false"
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("web-app-n8n", done.stderr)

    def test_a_start_that_used_up_the_budget_still_reads_the_log(self) -> None:
        with mock.patch.dict(os.environ, {"SECONDS": "5"}):
            done, spent = self._run(
                'echo \'{"consumer":"web-app-n8n"}\'', budget=5, swarm="false"
            )
        self.assertEqual(done.returncode, 1)
        self.assertIn("web-app-n8n", done.stderr)
        self.assertLess(spent, 5)

    def test_a_later_empty_read_does_not_hide_the_last_log(self) -> None:
        with tempfile.TemporaryDirectory() as reads:
            done, _ = self._run(
                f"mkdir '{reads}/first' 2>/dev/null || {{ mkdir '{reads}/later'; exec sleep 20; }}\n"
                'echo \'{"consumer":"web-app-n8n"}\'',
                budget=10,
                swarm="false",
            )
            self.assertIn("later", os.listdir(reads))
        self.assertEqual(done.returncode, 1)
        self.assertIn("web-app-n8n", done.stderr)

    def test_a_hanging_log_read_ends_with_the_budget(self) -> None:
        done, spent = self._run("exec sleep 20", budget=1, swarm="false")
        self.assertEqual(done.returncode, 1)
        self.assertLess(spent, 10)


if __name__ == "__main__":
    unittest.main()
