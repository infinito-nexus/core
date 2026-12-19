from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import read_text

from . import PROJECT_ROOT

MACHINE = PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "test" / "machine.sh"
DAEMON = Path(__file__).with_name("fixtures") / "daemon.sh"
BLOCK = "git clone https://example.invalid/core.git\ncd core\nmake install\n"


def _replay(
    reset_rc: int,
    down_rc: int,
    replay_rc: int,
    stub_env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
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
        log = root / "calls.log"
        result = subprocess.run(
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
                "STUB_RESET_RC": str(reset_rc),
                "STUB_DOWN_RC": str(down_rc),
                "STUB_REPLAY_RC": str(replay_rc),
                "STUB_LOG": str(log),
                "STUB_LEFTOVER": "",
                "STUB_STICKY": "0",
                "STUB_PS_RC": "0",
                "STUB_STICKY_VOLUME": "",
                **(stub_env or {}),
            },
        )
        return result, read_text(str(log)).splitlines()


def _first(calls: list[str], words: str) -> int:
    return next(i for i, call in enumerate(calls) if f" {words} " in f" {call} ")


class TestMachineStart(unittest.TestCase):
    def test_a_target_an_earlier_run_left_is_taken_down_before_the_new_one_starts(
        self,
    ) -> None:
        result, calls = _replay(reset_rc=0, down_rc=0, replay_rc=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(_first(calls, "down -v"), _first(calls, "up -d"))

    def test_a_leftover_target_that_cannot_be_taken_down_stops_the_replay(
        self,
    ) -> None:
        result, calls = _replay(reset_rc=1, down_rc=0, replay_rc=0)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs-guide-svc-stub", result.stderr)
        self.assertFalse(any(" up " in f" {call} " for call in calls), calls)


class TestMachineCleanup(unittest.TestCase):
    def test_a_target_the_daemon_cannot_stop_keeps_a_green_replay_green(
        self,
    ) -> None:
        result, _calls = _replay(
            reset_rc=0,
            down_rc=1,
            replay_rc=0,
            stub_env={"STUB_LEFTOVER": "ghost", "STUB_STICKY": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs-guide-svc-stub", result.stderr)

    def test_a_failed_down_force_removes_the_project_labelled_leftovers(
        self,
    ) -> None:
        result, calls = _replay(
            reset_rc=0,
            down_rc=1,
            replay_rc=0,
            stub_env={"STUB_LEFTOVER": "ghost"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rm -f -v ghost", calls)
        self.assertEqual(result.stderr, "")

    def test_a_volume_the_force_removal_leaves_behind_warns(self) -> None:
        result, calls = _replay(
            reset_rc=0,
            down_rc=1,
            replay_rc=0,
            stub_env={"STUB_LEFTOVER": "ghost", "STUB_STICKY_VOLUME": "ghost-data"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("volume rm -f ghost-data", calls)
        self.assertIn("docs-guide-svc-stub", result.stderr)

    def test_a_leftover_check_the_daemon_cannot_answer_warns(self) -> None:
        result, _calls = _replay(
            reset_rc=0,
            down_rc=1,
            replay_rc=0,
            stub_env={"STUB_PS_RC": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs-guide-svc-stub", result.stderr)

    def test_a_successful_down_force_removes_nothing(self) -> None:
        _result, calls = _replay(
            reset_rc=0,
            down_rc=0,
            replay_rc=0,
            stub_env={"STUB_LEFTOVER": "ghost"},
        )
        self.assertFalse(any(call.startswith("rm -f") for call in calls), calls)

    def test_a_target_the_daemon_cannot_stop_keeps_a_red_replay_red(
        self,
    ) -> None:
        result, _calls = _replay(reset_rc=0, down_rc=1, replay_rc=1)
        self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_a_clean_teardown_warns_nothing(self) -> None:
        result, _calls = _replay(reset_rc=0, down_rc=0, replay_rc=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
