from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "utils"
    / "unmount"
    / "nfs_mounts.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"
INNER_FIRST = ["/srv/share/my data", "/srv/share"]


def detached(*containers: str) -> list[str]:
    """Run nfs_mounts.sh for the containers and return what it unmounts.

    Args:
        containers: the names handed to the script.
    """
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        for name in ("docker", "awk", "umount"):
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        log = Path(tmp) / "calls.log"
        log.touch()
        env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STUB_AWK=shutil.which("awk"),
            STUB_LOG=str(log),
            STUB_MOUNTINFO=str(FIXTURES / "mountinfo.txt"),
        )
        subprocess.run(
            ["bash", str(SCRIPT), *containers],
            env=env,
            capture_output=True,
            check=True,
        )
        return log.read_text().splitlines()  # nocheck: cache-read  stub call log


class TestNfsMounts(unittest.TestCase):
    def test_every_nfs_mount_is_detached_the_inner_one_first(self) -> None:
        self.assertEqual(detached("node"), INNER_FIRST)

    def test_every_container_is_visited(self) -> None:
        self.assertEqual(detached("node", "target"), 2 * INNER_FIRST)


if __name__ == "__main__":
    unittest.main()
