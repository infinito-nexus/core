# covers: roles/user-backup/tasks/02_permissions_folders.yml
from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "user-backup" / "tasks" / "02_permissions_folders.yml"
ACCOUNT = 54321


@unittest.skipUnless(os.geteuid() == 0, "only root gives a folder away")
class TestPermissionsFolders(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "backups"

    def folder(self, name: str, owner: int, group: int, mode: int) -> Path:
        """
        Args:
            name: its place below the backups.
            owner: the account that has it before the deploy.
            group: its group.
            mode: its rights.
        """
        path = self.root / name
        path.mkdir(parents=True)
        os.chown(path, owner, group)
        path.chmod(mode)
        return path

    def deploy(self) -> None:
        scope = {"DIR_BACKUPS": str(self.root), "USER_BACKUP_USER": str(ACCOUNT)}
        render = Environment(undefined=StrictUndefined, autoescape=False).from_string  # noqa: S701 - renders a shell command, not HTML
        for task in load_yaml_any(str(TASKS)):
            command = task.get("ansible.builtin.shell")
            if command:
                subprocess.run(
                    ["sh", "-c", render(command).render(scope)], check=True, timeout=60
                )

    def rights(self, path: Path) -> tuple[int, int, int]:
        state = path.stat()
        return state.st_uid, state.st_gid, stat.S_IMODE(state.st_mode)

    def test_what_root_lets_the_account_list_stays_with_root(self) -> None:
        listed = self.folder("host/listed", 0, ACCOUNT, 0o750)
        inner = self.folder("host/listed/20260101000000", 0, 0, 0o700)
        other = self.folder("host/other", 0, 0, 0o755)
        shared = self.folder("host/shared", 0, ACCOUNT, 0o2770)
        older = self.folder("host/other/20260101000000", 0, 0, 0o755)
        self.deploy()
        self.deploy()
        self.assertEqual(self.rights(listed), (0, ACCOUNT, 0o750))
        self.assertEqual(self.rights(inner), (0, 0, 0o700))
        self.assertEqual(self.rights(older), (0, 0, 0o755))
        for path in (self.root, self.root / "host", other, shared):
            with self.subTest(path=path.name):
                self.assertEqual(self.rights(path)[:2], (ACCOUNT, ACCOUNT))
                self.assertEqual(self.rights(path)[2] & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
