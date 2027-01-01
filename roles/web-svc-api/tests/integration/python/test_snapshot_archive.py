# covers: roles/web-svc-api/tasks/00_core.yml roles/web-svc-api/vars/main.yml roles/web-svc-api/tests/integration/python/**
"""The archive of the deployed tree is readable by a user that is not root."""

from __future__ import annotations

import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/web-svc-api/tasks/00_core.yml"
SHELL = "ansible.builtin.shell"
PRIVATE_FILE = 0o600
PRIVATE_PROGRAM = 0o700
PRIVATE_FOLDER = 0o700


def _modes(root: Path) -> dict[str, int]:
    """
    Args:
        root: an empty folder.

    Returns:
        The mode of every member in the archive the role makes of a tree that
        only its owner may read.
    """
    tree = root / "tree/roles"
    tree.mkdir(parents=True)
    (tree / "text").write_text("text")
    (tree / "program").write_text("program")
    (tree / "text").chmod(PRIVATE_FILE)
    (tree / "program").chmod(PRIVATE_PROGRAM)
    tree.chmod(PRIVATE_FOLDER)
    archive = root / "snapshot.tar.gz"
    tasks: list[dict[str, Any]] = DataLoader().load_from_file(
        str(TASKS), trusted_as_template=True
    )
    task = next(task for task in tasks if SHELL in task)
    templar = Templar(
        loader=DataLoader(),
        variables={
            "API_SNAPSHOT_PATHS": ["roles"],
            "api_snapshot_archive": {"path": str(archive)},
        },
    )
    subprocess.run(
        [task["args"]["executable"], "-c", templar.template(task[SHELL])],
        cwd=root / "tree",
        check=True,
    )
    with tarfile.open(archive) as bundle:
        return {member.name: member.mode for member in bundle.getmembers()}


@unittest.skipUnless(shutil.which("tar"), "tar is required")
class TestSnapshotArchive(unittest.TestCase):
    def test_every_user_reads_what_only_the_owner_read_before(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            modes = _modes(Path(tmp))
        self.assertEqual(
            {"roles": 0o755, "roles/program": 0o755, "roles/text": 0o644}, modes
        )


if __name__ == "__main__":
    unittest.main()
