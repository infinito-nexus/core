from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

from ._fake_engine import CONTAINER, STOCK, FakeEngine

SCRIPT = PROJECT_ROOT / "roles/svc-db-postgres/files/shell/dump_pg_hba.sh"


class TestDumpPgHba(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = FakeEngine(self.root, **STOCK)
        self.diagnostics = self.root / "rescue diagnostics"

    def dump(self, address: str, **env: str) -> str:
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env=self.engine.env(
                POSTGRES_CONTAINER_ADDRESS=address,
                INFINITO_RESCUE_DIAGNOSTICS_DIR=str(self.diagnostics),
                **env,
            ),
            input="visible-in-ps\n",
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        report = self.diagnostics / "postgres-pg_hba.txt"
        return report.read_text()  # nocheck: cache-read tempdir

    def test_the_rules_of_the_engine_land_in_the_diagnostics_folder(self) -> None:
        self.engine.install("container", "container")
        self.assertEqual(
            self.dump(CONTAINER), f"hba_file={self.engine.hba}\n{self.engine.rules}"
        )

    def test_an_engine_out_of_reach_leaves_a_note_and_does_not_end_the_rescue(
        self,
    ) -> None:
        self.engine.install("container", "container")
        self.assertIn("could not be determined", self.dump("gone"))

    def test_a_host_without_the_wrapper_is_asked_through_docker(self) -> None:
        self.engine.install("docker", "container")
        for tool in ("awk", "bash", "cat", "env", "mkdir", "sed", "sh"):
            (self.engine.bin / tool).symlink_to(shutil.which(tool))
        report = self.dump(CONTAINER, PATH=str(self.engine.bin))
        self.assertIn(self.engine.rules, report)

    def test_the_password_is_no_argument_of_any_call(self) -> None:
        self.engine.install("container", "container")
        self.dump(CONTAINER)
        self.assertNotIn("visible-in-ps", self.engine.read("container.log"))


if __name__ == "__main__":
    unittest.main()
