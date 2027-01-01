"""A copy in the secrets backup carries the rights of its source, and only a finished backup carries the mark."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils.rsync import standin_rsync
from utils.cache.files import PROJECT_ROOT
from utils.recovery.base import stores_acls

SCRIPT = (
    PROJECT_ROOT / "roles" / "svc-bkp-secrets-2-local" / "files" / "shell" / "script.sh"
)
STUB = Path(__file__).parent / "fixtures" / "args.sh"
MARK = "mark-of-the-test"
ACL_VERSION = 2
OWNER, USER, GROUP, MASK, OTHER = 0x01, 0x02, 0x04, 0x10, 0x20
NO_ID = 0xFFFFFFFF


def backup_folder_acl(user: int) -> bytes:
    """The default access list roles/user-backup puts on the backup folder.

    Args:
        user: uid of the backup user.

    Returns:
        The value of the attribute system.posix_acl_default.
    """
    entries = (
        (OWNER, 7, NO_ID),
        (USER, 7, user),
        (GROUP, 0, NO_ID),
        (MASK, 7, NO_ID),
        (OTHER, 0, NO_ID),
    )
    return struct.pack("<I", ACL_VERSION) + b"".join(
        struct.pack("<HHI", *entry) for entry in entries
    )


class TestSecretsSnapshot(unittest.TestCase):
    def test_a_copy_inherits_no_access_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            if not stores_acls(root):
                self.skipTest("the temporary folder takes no access lists")
            source, backups, bin_dir = root / "ca", root / "backups", root / "bin"
            for folder in (source, backups, bin_dir):
                folder.mkdir()
            bundle = source / "ca-bundle.crt"
            bundle.write_text("root certificate\n")
            bundle.chmod(0o644)
            for name in ("cp", "sha256sum"):
                (bin_dir / name).symlink_to(STUB)
            os.setxattr(
                backups, "system.posix_acl_default", backup_folder_acl(os.getuid())
            )
            done = subprocess.run(
                ["bash", str(SCRIPT), str(backups), "secrets", MARK, f"ca={source}"],
                env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            (copy,) = backups.glob(f"etc/machine-id/secrets/*/files/ca/{bundle.name}")
            self.assertEqual(copy.stat().st_mode & 0o777, 0o644)
            self.assertNotIn("system.posix_acl_access", os.listxattr(copy))

    def test_only_a_finished_generation_carries_the_mark(self) -> None:
        for ends, finished in (((0, 0), True), ((0, 23), False)):
            with self.subTest(rsync=ends), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sources = [root / "ca", root / "tokens"]
                backups, bin_dir = root / "backups", root / "bin"
                for folder in (*sources, backups, bin_dir):
                    folder.mkdir()
                (bin_dir / "cp").symlink_to(STUB)
                env = standin_rsync(root, ends)
                env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
                done = subprocess.run(
                    ["bash", str(SCRIPT), str(backups), "secrets", MARK]
                    + [f"{source.name}={source}" for source in sources],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(done.returncode == 0, finished, done.stderr)
                (generation,) = backups.glob("*/secrets/*")
                self.assertEqual(
                    sorted(entry.name for entry in generation.iterdir()),
                    ["files", MARK] if finished else ["files"],
                )


if __name__ == "__main__":
    unittest.main()
