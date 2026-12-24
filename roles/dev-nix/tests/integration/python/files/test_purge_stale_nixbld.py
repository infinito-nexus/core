from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/dev-nix/files/shell/purge_stale_nixbld.sh"
ACCOUNTS = Path(__file__).parent / "fixtures" / "accounts.sh"
HOST_FOLDER = re.compile(r"(?<![\w.!])/(nix|root|usr)/")
TOOLS = ("awk", "bash", "grep", "sed", "seq")
OPERATOR = "operator:x:1000:1000::/home/operator:/bin/bash\n"
OTHER_GROUP = "users:x:100:operator\n"
DESCENDING = range(999, 967, -1)
ASCENDING = range(999, 1031)


class TestPurgeStaleNixbld(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = read_text(str(SCRIPT))
        for literal in ("/nix/", "/root/", "/usr/"):
            self.assertIn(literal, source)
        self.script = self.root / "purge_stale_nixbld.sh"
        self.script.write_text(HOST_FOLDER.sub(rf"{self.root}/\1/", source))
        self.etc = self.root / "etc"
        self.etc.mkdir()
        (self.etc / "passwd").write_text(OPERATOR)
        (self.etc / "group").write_text(OTHER_GROUP)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for tool in ("getent", "id", "userdel", "groupdel"):
            (self.bin / tool).symlink_to(ACCOUNTS)
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))

    def build_users(self, uids: range) -> None:
        """
        Args:
            uids: the UID of nixbld1, nixbld2 and so on.
        """
        names = [f"nixbld{number}" for number in range(1, len(uids) + 1)]
        with (self.etc / "passwd").open("a") as passwd:
            for name, uid in zip(names, uids, strict=True):
                passwd.write(f"{name}:x:{uid}:30000::/var/empty:/sbin/nologin\n")
        with (self.etc / "group").open("a") as group:
            group.write(f"nixbld:x:30000:{','.join(names)}\n")

    def purge(self, busy: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [shutil.which("bash"), str(self.script)],
            env={
                "PATH": str(self.bin),
                "STUB_ETC": str(self.etc),
                "STUB_BUSY": busy,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def accounts(self) -> tuple[str, str]:
        return (
            (self.etc / "passwd").read_text(),  # nocheck: cache-read tempdir
            (self.etc / "group").read_text(),  # nocheck: cache-read tempdir
        )

    def assert_untouched(self, before: tuple[str, str]) -> None:
        self.assertEqual(self.accounts(), before, "a build user in use was removed")

    def test_descending_build_users_go_with_their_group_and_nobody_else(self) -> None:
        self.build_users(DESCENDING)
        done = self.purge(busy="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.accounts(), (OPERATOR, OTHER_GROUP))
        self.assertIn("[CHANGED]", done.stdout)

    def test_the_ascending_users_of_the_installer_stay(self) -> None:
        self.build_users(ASCENDING)
        before = self.accounts()
        done = self.purge(busy="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_untouched(before)

    def test_an_installed_nix_keeps_its_users_whatever_their_order(self) -> None:
        self.build_users(DESCENDING)
        before = self.accounts()
        for place in ("nix/var/nix/profiles/default/bin", "usr/local/bin"):
            with self.subTest(place=place):
                binary = self.root / place / "nix"
                binary.parent.mkdir(parents=True)
                binary.symlink_to(ACCOUNTS)
                done = self.purge(busy="")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assert_untouched(before)
                binary.unlink()

    def test_a_store_without_a_nix_binary_is_a_case_for_a_person(self) -> None:
        self.build_users(DESCENDING)
        before = self.accounts()
        (self.root / "nix" / "store").mkdir(parents=True)
        done = self.purge(busy="")
        self.assert_untouched(before)
        self.assertNotEqual(done.returncode, 0, "the installer runs into the old store")

    def test_a_host_without_build_users_passes_unchanged(self) -> None:
        done = self.purge(busy="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("[CHANGED]", done.stdout)

    def test_a_user_that_cannot_be_removed_fails_the_run_and_keeps_the_group(
        self,
    ) -> None:
        self.build_users(DESCENDING)
        done = self.purge(busy="nixbld7")
        self.assertNotEqual(done.returncode, 0, "the installer runs into the old user")
        passwd, group = self.accounts()
        self.assertIn("nixbld7:", passwd)
        self.assertIn("nixbld:", group)


if __name__ == "__main__":
    unittest.main()
