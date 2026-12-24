from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/dev-nix/files/shell/aggressive_prune_nix.sh"
NIX_TOOL = Path(__file__).parent / "fixtures" / "nix_tool.sh"
COLLECT = "nix-collect-garbage -d"
STORE_GC = "nix-store --gc"
OPTIMISE = "nix store optimise"
BUSY = 'error: cannot unlink "/nix/store/x-build": Directory not empty\n'


class TestAggressivePruneNix(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.bin = root / "nix profile" / "bin"
        self.bin.mkdir(parents=True)
        self.refusals = root / "refusals"
        self.refusals.mkdir()
        self.log = root / "nix.log"

    def installed(self, *tools: str) -> None:
        for tool in tools:
            (self.bin / tool).symlink_to(NIX_TOOL)

    def refuses(self, call: str, message: str) -> None:
        (self.refusals / call).write_text(message)

    def prune(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT), str(self.bin / "nix")],
            env={
                "PATH": os.environ["PATH"],
                "STUB_LOG": str(self.log),
                "STUB_REFUSALS": str(self.refusals),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_old_generations_go_before_the_store_is_collected_and_optimised(
        self,
    ) -> None:
        self.installed("nix", "nix-store", "nix-collect-garbage")
        done = self.prune()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), [COLLECT, STORE_GC, OPTIMISE])

    def test_a_build_folder_still_in_use_does_not_stop_the_clean_up(self) -> None:
        self.installed("nix", "nix-store", "nix-collect-garbage")
        self.refuses(COLLECT, BUSY)
        done = self.prune()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), [COLLECT, STORE_GC, OPTIMISE])

    def test_any_other_collector_failure_ends_the_run_with_its_status(self) -> None:
        self.installed("nix", "nix-store", "nix-collect-garbage")
        self.refuses(COLLECT, "error: opening lock file: Permission denied\n")
        done = self.prune()
        self.assertEqual(done.returncode, 3)
        self.assertIn("Permission denied", done.stdout + done.stderr)
        self.assertEqual(self.calls(), [COLLECT])

    def test_a_profile_with_the_nix_command_alone_is_collected_through_it(
        self,
    ) -> None:
        self.installed("nix")
        done = self.prune()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(set(self.calls())), ["nix store gc", OPTIMISE])

    def test_a_nix_without_the_optimise_command_optimises_through_nix_store(
        self,
    ) -> None:
        self.installed("nix", "nix-store", "nix-collect-garbage")
        self.refuses(OPTIMISE, "error: experimental feature 'nix-command' is off\n")
        done = self.prune()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls()[-1], "nix-store --optimise")


if __name__ == "__main__":
    unittest.main()
