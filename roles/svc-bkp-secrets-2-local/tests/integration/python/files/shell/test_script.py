"""A copy in the secrets backup carries the rights of its source, not those of the backup folder."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.recovery.base import stores_acls

SCRIPT = (
    PROJECT_ROOT / "roles" / "svc-bkp-secrets-2-local" / "files" / "shell" / "script.sh"
)
STUBS = {"cp": "true", "sha256sum": "echo"}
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
            for name, program in STUBS.items():
                (bin_dir / name).symlink_to(shutil.which(program))
            os.setxattr(
                backups, "system.posix_acl_default", backup_folder_acl(os.getuid())
            )
            done = subprocess.run(
                ["bash", str(SCRIPT), str(backups), "secrets", f"ca={source}"],
                env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            (copy,) = backups.glob(f"etc/machine-id/secrets/*/files/ca/{bundle.name}")
            self.assertEqual(copy.stat().st_mode & 0o777, 0o644)
            self.assertNotIn("system.posix_acl_access", os.listxattr(copy))


if __name__ == "__main__":
    unittest.main()
