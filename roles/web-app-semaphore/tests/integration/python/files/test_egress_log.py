from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_egress_log"
)
EGRESS = _unit.EGRESS
PROBE = _unit.PROBE
SERVICE = _unit.SERVICE
TARGET = _unit.TARGET
TEST_SH = _unit.TEST_SH
squid = _unit.squid

STALE, MARK, FRESH = 1_700_000_000, 1_700_000_100, 1_700_000_200
SINCE_READ = 'journalctl --since "@${SEMAPHORE_TEST_JOURNAL_SINCE}"'
BOOT_READ = "journalctl --boot"
JOURNAL_STUB = f"""#!{sys.executable} -I
import json
import os
import sys

floor = None
if "--since" in sys.argv:
    floor = int(sys.argv[sys.argv.index("--since") + 1].removeprefix("@"))
with open(os.environ["ENTRIES"], encoding="utf-8") as handle:
    for stamp, container, message in json.load(handle):
        if floor is None or stamp >= floor:
            print(json.dumps({{"CONTAINER_NAME": container, "MESSAGE": message}}))
"""


def cli_check(test_sh, entries, since=str(MARK)):
    """Args:
    test_sh: the text of ``tests/e2e/cli/test.sh``, possibly planted.
    entries: ``(epoch, CONTAINER_NAME, MESSAGE)`` of every entry the journal
        of the stack host holds, before and after the mark.
    since: ``SEMAPHORE_TEST_JOURNAL_SINCE``, the epoch the role deploy marked.

    Returns:
        ``(status, line)`` of the CLI check on the stack host, read through a
        ``journalctl`` that honours ``--since @<epoch>`` and reads the whole
        boot without it.
    """
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        stubs = root / "bin"
        stubs.mkdir()
        (stubs / "journalctl").write_text(JOURNAL_STUB)
        (stubs / "journalctl").chmod(0o755)
        (root / "entries.json").write_text(json.dumps(list(entries)))
        (root / "test").mkdir()
        (root / "test" / "test.sh").write_text(test_sh)
        (root / "test" / "egress_log.py").write_text(read_text(str(PROBE)))
        run = subprocess.run(
            ["bash", str(root / "test" / "test.sh")],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
            env={
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "ENTRIES": str(root / "entries.json"),
                "SEMAPHORE_TEST_EGRESS_SERVICE": SERVICE,
                "SEMAPHORE_TEST_IS_STACK_HOST": "true",
                "SEMAPHORE_TEST_JOURNAL_SINCE": since,
                "SEMAPHORE_TEST_LOG_TAG": "web-app-semaphore",
                "SEMAPHORE_TEST_REFUSED_TARGET": TARGET,
                "SEMAPHORE_TEST_WORKSPACES_SKIP": "",
            },
        )
        return run.returncode, run.stdout.strip()


STALE_REFUSAL = (STALE, EGRESS, squid("TCP_DENIED/403", TARGET))
STALE_TUNNEL = (STALE, EGRESS, squid("TCP_TUNNEL/200", TARGET))
FRESH_REFUSAL = (FRESH, EGRESS, squid("TCP_DENIED/403", TARGET))


class TestJournalSinceMark(unittest.TestCase):
    def setUp(self):
        self.test_sh = read_text(str(TEST_SH))

    def test_only_the_lines_after_the_mark_decide(self):
        self.assertEqual(cli_check(self.test_sh, [STALE_REFUSAL])[0], 2)
        self.assertEqual(cli_check(self.test_sh, [STALE_TUNNEL, FRESH_REFUSAL])[0], 0)

    def test_a_run_without_a_mark_skips(self):
        status, line = cli_check(self.test_sh, [STALE_REFUSAL], since="")
        self.assertEqual(status, 0)
        self.assertTrue(line.startswith("SKIP: this run deployed no "), line)

    def test_negative_control_a_boot_wide_read_lets_a_stale_line_decide(self):
        self.assertEqual(self.test_sh.count(SINCE_READ), 1)
        planted = self.test_sh.replace(SINCE_READ, BOOT_READ)
        self.assertEqual(cli_check(planted, [STALE_REFUSAL])[0], 0)
        self.assertEqual(cli_check(planted, [STALE_TUNNEL, FRESH_REFUSAL])[0], 1)


if __name__ == "__main__":
    unittest.main()
