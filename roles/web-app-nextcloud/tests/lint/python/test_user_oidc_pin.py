from __future__ import annotations

import re
import unittest
from pathlib import PurePosixPath

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

PIN = load_yaml_any(
    str(PROJECT_ROOT / "roles" / "web-app-nextcloud" / ROLE_FILE_VARS_MAIN)
)["NEXTCLOUD_USER_OIDC_PIN"]
SHA256 = re.compile(r"[0-9a-f]{64}")
RELEASE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
MIGRATION = re.compile(r"Version(\d{2})(\d{2})(\d{2})Date\d{14}\.php")


def _release(version: str) -> tuple[int, int, int]:
    """Args:
        version: a ``<major>.<minor>.<patch>`` release.

    Returns:
        The release as a comparable tuple.
    """
    match = RELEASE.fullmatch(version)
    if match is None:
        raise AssertionError(f"{version!r} is no <major>.<minor>.<patch> release")
    return tuple(int(part) for part in match.groups())


class TestUserOidcPin(unittest.TestCase):
    def test_every_file_carries_a_sha256(self) -> None:
        self.assertTrue(PIN["files"])
        for path, digest in PIN["files"].items():
            with self.subTest(path=path):
                self.assertIsNotNone(SHA256.fullmatch(str(digest)), digest)

    def test_every_migration_runs_after_the_base_version(self) -> None:
        base = _release(PIN["base_version"])
        migrations = [
            MIGRATION.fullmatch(PurePosixPath(path).name)
            for path in PIN["files"]
            if PurePosixPath(path).parent == PurePosixPath("lib/Migration")
        ]
        self.assertTrue(migrations)
        for match in migrations:
            with self.subTest(migration=match.group(0) if match else None):
                self.assertIsNotNone(match)
                self.assertGreater(tuple(int(part) for part in match.groups()), base)


if __name__ == "__main__":
    unittest.main()
