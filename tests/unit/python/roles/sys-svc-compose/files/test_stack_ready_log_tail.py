from __future__ import annotations

import importlib.util
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "stack_ready_harness", str(Path(__file__).with_name("test_stack_ready.py"))
)
_harness = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_harness)

LOG_LINE = "app log line 7f3a9c"
LOGS_WRAPPER = f"""#!/usr/bin/env bash
if [ "$1 $2" = "service logs" ]; then
	printf '%s\\n' '{LOG_LINE}'
	exit 0
fi
exec "$(dirname "$0")/docker-base" "$@"
"""
TIMEOUT_STUB = '#!/usr/bin/env bash\nshift\nexec "$@"\n'
REJECTED_PS = "demo_reg.1 desired=Ready current=Rejected error=No such image\n"
REJECTED_ERRORS = "demo_reg.1|Rejected 3 seconds ago|No such image\n"


class TestStackReadyLogTail(unittest.TestCase):
    def _run(self, show: str | None) -> subprocess.CompletedProcess:
        """Poll the gate once for a service whose only task was rejected.

        Args:
            show: value of SHOW_SERVICE_LOGS, or ``None`` to leave it unset.
        """
        with tempfile.TemporaryDirectory() as tmp:
            stub_bin = Path(tmp) / "bin"
            stub_bin.mkdir()
            (stub_bin / "docker-base").write_text(_harness.STUB)
            (stub_bin / "docker").write_text(LOGS_WRAPPER)
            (stub_bin / "timeout").write_text(TIMEOUT_STUB)
            for stub in stub_bin.iterdir():
                stub.chmod(0o755)
            env = dict(os.environ)
            env.pop("SHOW_SERVICE_LOGS", None)
            env.update(
                STACK="demo",
                FATAL_GRACE="180",
                STACK_SERVICES="demo_reg 0/1\n",
                SERVICE_PS=REJECTED_PS,
                SERVICE_ERRORS=REJECTED_ERRORS,
                SERVICE_UPDATED_AT=str(int(time.time())),
                PATH=f"{stub_bin}:{env['PATH']}",
                BASH_ENV="",
            )
            if show is not None:
                env["SHOW_SERVICE_LOGS"] = show
            return subprocess.run(
                ["bash", str(_harness.GATE)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_without_the_switch_only_name_and_task_state_are_printed(self) -> None:
        for show in (None, "0"):
            with self.subTest(show=show):
                proc = self._run(show)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("stuck: demo_reg", proc.stderr)
                self.assertIn("current=Rejected", proc.stderr)
                self.assertNotIn(LOG_LINE, proc.stderr)

    def test_the_switch_prints_the_log_tail(self) -> None:
        proc = self._run("1")
        self.assertEqual(proc.returncode, 2)
        self.assertIn(f"    log: {LOG_LINE}", proc.stderr)


if __name__ == "__main__":
    unittest.main()
