from __future__ import annotations

import importlib
import posixpath
import re
import unittest
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.upstream.directive import classify, directives_in

ROLE = "web-app-nextcloud"
VARS = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_VARS_MAIN
PIN_KEY = "NEXTCLOUD_USER_OIDC_PIN"
PIN = load_yaml_any(str(VARS))[PIN_KEY]
COMMIT = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
RELEASE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
MIGRATION = re.compile(r"Version(\d{2})(\d{2})(\d{2})Date\d{14}\.php")
RAW_HOST = "raw.githubusercontent.com"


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


def _pinned_plugins(plugin: str) -> list[str]:
    """Args:
        plugin: the inventory override of ``services.sso.oidc.plugin``.

    Returns:
        ``NEXTCLOUD_PINNED_PLUGINS`` rendered through the role's real vars.
    """
    provider = importlib.import_module(
        "tests.unit.python.roles.web-app-nextcloud.test_user_oidc_provider"
    )
    return provider.render("{{ NEXTCLOUD_PINNED_PLUGINS }}", plugin)


class TestUserOidcPin(unittest.TestCase):
    def test_the_commit_is_a_full_sha(self) -> None:
        self.assertRegex(PIN["commit"], COMMIT)
        self.assertEqual(len(PIN["commit"]), 40)

    def test_every_file_carries_a_sha256(self) -> None:
        self.assertTrue(PIN["files"])
        for path, digest in PIN["files"].items():
            with self.subTest(path=path):
                self.assertIsNotNone(SHA256.fullmatch(str(digest)), digest)

    def test_every_file_stays_inside_the_app(self) -> None:
        for path in PIN["files"]:
            with self.subTest(path=path):
                self.assertFalse(PurePosixPath(path).is_absolute())
                self.assertEqual(posixpath.normpath(path), path)
                self.assertEqual(PurePosixPath(path).parts[0], "lib")

    def test_the_base_version_is_a_release(self) -> None:
        _release(PIN["base_version"])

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

    def test_the_files_come_from_a_fork_of_the_pull_request_repository(self) -> None:
        reference = classify(PIN["pull_request"])
        self.assertIsNotNone(reference)
        source = urlsplit(PIN["source"])
        self.assertEqual(source.scheme, "https")
        self.assertEqual(source.hostname, RAW_HOST)
        owner, repository = PurePosixPath(source.path.strip("/")).parts
        self.assertTrue(owner)
        self.assertEqual(repository, PurePosixPath(reference.project).name)

    def test_the_upstream_directive_names_the_pinned_pull_request(self) -> None:
        lines = read_text(str(VARS)).splitlines()
        line_above_pin = lines.index(f"{PIN_KEY}:")
        directive_lines = {
            directive.line: directive.text
            for directive in directives_in(str(VARS), lines)
        }
        self.assertEqual(directive_lines.get(line_above_pin), PIN["pull_request"])

    def test_the_app_store_update_holds_user_oidc_while_it_is_selected(self) -> None:
        self.assertIn("user_oidc", _pinned_plugins("user_oidc"))

    def test_another_plugin_leaves_user_oidc_to_the_app_store(self) -> None:
        self.assertNotIn("user_oidc", _pinned_plugins("sociallogin"))


if __name__ == "__main__":
    unittest.main()
