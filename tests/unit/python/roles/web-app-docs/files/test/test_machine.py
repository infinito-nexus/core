from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from . import PROJECT_ROOT

MACHINE = PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "test" / "machine.sh"
DAEMON = Path(__file__).with_name("fixtures") / "daemon.sh"
BLOCK = "git clone https://example.invalid/core.git\ncd core\nmake install\n"


def _replay(down_rc: int, replay_rc: int) -> subprocess.CompletedProcess[str]:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        bin_dir, src, work = root / "bin", root / "src", root / "work"
        for path in (bin_dir, src, work):
            path.mkdir()
        for name in ("docker", "container"):
            (bin_dir / name).symlink_to(DAEMON)
        (src / ".env").write_text("INFINITO_PARENT_IMAGE=stub/base\n", encoding="utf-8")
        block = root / "block.sh"
        block.write_text(BLOCK, encoding="utf-8")
        return subprocess.run(
            ["bash", str(MACHINE), str(block)],
            check=False,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            env={
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(root),
                "DOCS_TEST_ROLE": "svc-stub",
                "DOCS_TEST_SRC_DIR": str(src),
                "DOCS_TEST_DOMAIN": "example.invalid",
                "DOCS_TEST_WORK": str(work),
                "DOCS_TEST_REPLAY_PUBKEY": "ssh-ed25519 AAAA stub",
                "STUB_ADDRESS": "192.0.2.10",
                "STUB_DOWN_RC": str(down_rc),
                "STUB_REPLAY_RC": str(replay_rc),
            },
        )


class TestMachineCleanup(unittest.TestCase):
    def test_a_target_the_daemon_cannot_stop_keeps_a_green_replay_green(
        self,
    ) -> None:
        result = _replay(down_rc=1, replay_rc=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stderr.strip(), "a failed teardown stays silent")

    def test_a_target_the_daemon_cannot_stop_keeps_a_red_replay_red(
        self,
    ) -> None:
        result = _replay(down_rc=1, replay_rc=1)
        self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_a_clean_teardown_warns_nothing(self) -> None:
        result = _replay(down_rc=0, replay_rc=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
