from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/sys-cleanup/files/shell/cleanup_caches.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PATH_LITERALS = ("/home/", "/root/", "/var/cache/")
REAL_PROGRAMS = ("bash", "mktemp", "mv")
CACHES = (".cache/go-build", ".cache/pip", ".cache/yarn", ".npm")
KEPT = (".cache/mozilla/entry", ".npmrc", "work/.npm/entry")


class TestCleanupCaches(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "host"
        self.trash = Path(tmp.name) / "trash"
        self.bin_dir = Path(tmp.name) / "bin"
        for directory in (self.root, self.trash, self.bin_dir):
            directory.mkdir()
        source = read_text(str(SCRIPT))
        for literal in PATH_LITERALS:
            self.assertIn(literal, source)
        self.script = Path(tmp.name) / "cleanup_caches.sh"
        self.script.write_text(
            re.sub(
                "|".join(PATH_LITERALS), lambda found: f"{self.root}{found[0]}", source
            )
        )
        for name in REAL_PROGRAMS:
            (self.bin_dir / name).symlink_to(shutil.which(name))
        (self.bin_dir / "rm").symlink_to(FIXTURES / "rm.sh")
        self.log = Path(tmp.name) / "calls.log"
        self.log.touch()

    def host_file(self, name: str) -> str:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return name

    def left(self) -> set[str]:
        return {
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")  # nocheck: project-walk tempdir
            if path.is_file()
        }

    def clean(self, *managers: str, failing: str) -> list[str]:
        """
        Args:
            managers: the package managers of the host.
            failing: regular expression of the calls that fail; empty for none.

        Returns:
            The logged calls of the package managers.
        """
        for name in managers:
            (self.bin_dir / name).symlink_to(FIXTURES / "log_call.sh")
        done = subprocess.run(
            ["bash", str(self.script)],
            env={
                "PATH": str(self.bin_dir),
                "STUB_FAILING": failing,
                "STUB_LOG": str(self.log),
                "STUB_ROOT": str(self.root),
                "STUB_TRASH": str(self.trash),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.log.read_text()  # nocheck: cache-read tempdir
        return calls.splitlines()

    def test_root_and_every_user_lose_their_tool_caches_and_keep_the_rest(self) -> None:
        kept = set()
        for home in ("root", "home/alice", "home/bob"):
            for folder in CACHES:
                self.host_file(f"{home}/{folder}/entry")
            kept |= {self.host_file(f"{home}/{name}") for name in KEPT}
        self.clean(failing="")
        self.assertEqual(self.left(), kept)

    def test_only_the_package_managers_of_the_host_are_called(self) -> None:
        for manager in ("apt-get", "pacman"):
            with self.subTest(manager=manager):
                self.log.write_text("")
                calls = self.clean(manager, failing="")
                self.assertEqual([call.split()[0] for call in calls], [manager])
                (self.bin_dir / manager).unlink()

    def test_failing_package_managers_do_not_stop_the_cleanup(self) -> None:
        for name in ("var/cache/dnf", "var/cache/yum", "home/alice/.cache/pip"):
            self.host_file(f"{name}/entry")
        managers = ("apt-get", "pacman", "dnf", "yum")
        calls = self.clean(*managers, failing=".")
        self.assertEqual({call.split()[0] for call in calls}, set(managers))
        self.assertEqual(self.left(), set())


if __name__ == "__main__":
    unittest.main()
