from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-storage-nfs-client/files/shell/premount_state.sh"
MOUNTINFO = "/proc/self/mountinfo"


def _nfs_mount(point: Path) -> str:
    return f"36 35 0:48 / {point} rw,relatime shared:1 - nfs4 10.0.0.2:/state rw\n"


class TestPremountState(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        self.assertIn(MOUNTINFO, source)
        self.mountinfo = self.root / "mountinfo"
        self.mountinfo.write_text("")
        self.script = self.root / SCRIPT.name
        self.script.write_text(source.replace(MOUNTINFO, str(self.mountinfo)))
        self.state = self.root / "lib" / "infinito"

    def probe(self, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script)],
            env={"PATH": os.environ["PATH"], **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_state(self, state: str) -> None:
        probed = self.probe(DIR_VAR_LIB=str(self.state))
        self.assertEqual(
            (probed.returncode, probed.stdout), (0, f"STATE={state}\n"), probed.stderr
        )

    def test_a_directory_that_does_not_exist_yet_is_empty(self) -> None:
        self.assert_state("empty")

    def test_a_directory_without_entries_is_empty(self) -> None:
        self.state.mkdir(parents=True)
        self.assert_state("empty")

    def test_a_single_hidden_file_counts_as_local_data(self) -> None:
        self.state.mkdir(parents=True)
        (self.state / ".env").write_text("local")
        self.assert_state("has-local-data")

    def test_the_content_of_an_already_mounted_share_is_no_local_data(self) -> None:
        self.state.mkdir(parents=True)
        (self.state / "volume").write_text("shared")
        self.mountinfo.write_text(_nfs_mount(self.state))
        self.assert_state("mounted")

    def test_mounts_beside_and_below_the_directory_do_not_hide_local_data(self) -> None:
        self.state.mkdir(parents=True)
        (self.state / "volume").write_text("local")
        self.mountinfo.write_text(
            _nfs_mount(self.state.with_name("infinito-node"))
            + _nfs_mount(self.state / "backup")
        )
        self.assert_state("has-local-data")

    def test_without_the_directory_it_answers_nothing(self) -> None:
        probed = self.probe()
        self.assertNotEqual(probed.returncode, 0)
        self.assertEqual(probed.stdout, "")


if __name__ == "__main__":
    unittest.main()
