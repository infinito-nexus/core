from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-bkp-secrets-2-local/files/shell/script.sh"
FIXTURES = Path(__file__).parent / "fixtures"
MACHINE_ID = "/etc/machine-id"
SSH_DIR = "/etc/ssh/"
REPOSITORY = "backup-secrets-to-local"
TOKEN = "secrets/token"


@unittest.skipUnless(
    shutil.which("rsync"), "rsync is required to store a hard-linked generation"
)
class TestSecretsBackup(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.ssh = self.root / "ssh"
        self.backups = self.root / "backups"
        for directory in (self.bin, self.ssh, self.backups):
            directory.mkdir()
        (self.bin / "date").symlink_to(FIXTURES / "date.sh")
        machine_id = self.root / "machine-id"
        machine_id.write_text("0123456789abcdef\n")
        machine_hash = hashlib.sha256(b"0123456789abcdef\n").hexdigest()
        self.repository = self.backups / machine_hash / REPOSITORY
        source = read_text(str(SCRIPT))
        for literal, path in ((MACHINE_ID, machine_id), (SSH_DIR, f"{self.ssh}/")):
            self.assertIn(literal, source)
            source = source.replace(literal, str(path))
        self.script = self.root / "script.sh"
        self.script.write_text(source)
        self.secrets = self.root / "secrets = live"
        self.secrets.mkdir()
        self.token = self.secrets / "token"
        self.token.write_text("first")
        self.token.chmod(0o600)

    def back_up(self, generation: str, *specs: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script), str(self.backups), REPOSITORY, *specs],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_GENERATION": generation,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def stored(self, generation: str, name: str) -> Path:
        return self.repository / generation / "files" / name

    def test_a_source_lands_under_its_name_with_its_permissions(self) -> None:
        done = self.back_up("1", f"secrets={self.secrets}")
        self.assertEqual(done.returncode, 0, done.stderr)
        token = self.stored("1", TOKEN)
        self.assertTrue(
            token.is_file(),
            f"a source with an equals sign in its path is not stored: {done.stdout}",
        )
        content = token.read_text()  # nocheck: cache-read tempdir
        self.assertEqual(content, "first")
        self.assertEqual(stat.S_IMODE(token.stat().st_mode), 0o600)

    def test_an_absent_source_does_not_keep_the_next_one_from_the_backup(self) -> None:
        done = self.back_up("1", f"ca={self.root / 'no-ca'}", f"secrets={self.secrets}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(
            self.stored("1", TOKEN).is_file(),
            f"the source after the absent one is not stored: {done.stdout}",
        )
        self.assertFalse(
            self.stored("1", "ca").exists(),
            "an empty 'ca' folder would make a recovery empty the live CA",
        )

    def test_an_unchanged_file_is_a_hard_link_into_the_newest_generation(self) -> None:
        self.back_up("1", f"secrets={self.secrets}")
        self.token.write_text("second")
        self.back_up("2", f"secrets={self.secrets}")
        done = self.back_up("3", f"secrets={self.secrets}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(
            self.stored("3", TOKEN).samefile(self.stored("2", TOKEN)),
            "generation 3 holds its own copy of a file that generation 2 already has",
        )

    def test_the_node_identity_is_part_of_every_generation(self) -> None:
        for key in ("ssh_host_ed25519_key", "ssh_host_ed25519_key.pub", "sshd_config"):
            (self.ssh / key).write_text(key)
        self.back_up("1", f"secrets={self.secrets}")
        self.assertEqual(
            sorted(path.name for path in self.stored("1", "node").iterdir()),
            ["machine-id", "ssh_host_ed25519_key", "ssh_host_ed25519_key.pub"],
        )

    def test_a_host_without_ssh_keys_still_gets_its_backup(self) -> None:
        done = self.back_up("1", f"secrets={self.secrets}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            [path.name for path in self.stored("1", "node").iterdir()], ["machine-id"]
        )

    def test_a_failed_node_copy_removes_only_the_unfinished_generation(self) -> None:
        self.back_up("1", f"secrets={self.secrets}")
        (self.bin / "cp").symlink_to(FIXTURES / "failing.sh")
        done = self.back_up("2", f"secrets={self.secrets}")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(
            [path.name for path in self.repository.iterdir()],
            ["1"],
            "a half-written generation would be the newest one a recovery picks",
        )


if __name__ == "__main__":
    unittest.main()
