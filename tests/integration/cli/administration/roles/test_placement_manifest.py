from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.roles import placement
from cli.administration.roles.declaration import PINNED_BY
from cli.administration.roles.marker import MARKER_FILE, is_placed, provenance
from cli.administration.roles.placement import pull
from utils.roles.custom import MANIFEST_FILE, CustomRoleError
from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

from ._fixtures import (
    ROLE,
    ROLE_PATH,
    declaration,
    git,
    inventory,
    local_role,
    role_repo,
    roles_dir,
    write,
)

URL = "https://example.invalid/acme/demo.git"
OTHER = "web-app-cst-other"


class _ManifestFixture:
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.roles = roles_dir(self.root / "core", "web-app-nextcloud")
        self.work = self.root / "core" / "build" / "custom-roles"
        self.repo = role_repo(self.root)
        write(self.repo / ROLE_PATH / ROLE_FILE_TASKS_MAIN, "release: v2\n")
        git(self.repo, "commit", "-q", "-am", "v2")
        git(self.repo, "tag", "-a", "v2.0.0", "-m", "v2")
        redirect = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": f"url.{self.repo}.insteadOf",
                "GIT_CONFIG_VALUE_0": URL,
            },
        )
        redirect.start()
        self.addCleanup(redirect.stop)
        self.inventories = 0
        self.pin("v1.0.0")

    def commit_of(self, tag: str) -> str:
        return git(self.repo, "rev-parse", f"{tag}^{{commit}}").strip()

    def pin(self, version: str, commit: str | None = None) -> None:
        entry = {
            "url": URL,
            "version": version,
            "commit": commit or self.commit_of(version),
            "path": ROLE_PATH,
        }
        manifest = self.roles.parent / MANIFEST_FILE
        manifest.unlink(missing_ok=True)
        write(manifest, json.dumps({ROLE: entry}))

    def pull_inventory(self, applications: dict, groups: tuple[str, ...]) -> list[str]:
        self.inventories += 1
        base = self.root / f"inventory-{self.inventories}"
        return pull(inventory(base, list(groups), applications), self.roles, self.work)

    def release(self) -> str:
        tasks = self.roles / ROLE / ROLE_FILE_TASKS_MAIN
        return tasks.read_text(encoding="utf-8")  # nocheck: cache-read tempdir


class TestManifestPull(_ManifestFixture, unittest.TestCase):
    def test_pinned_role_is_placed_without_an_inventory(self):
        lines = pull(None, self.roles, self.work)
        self.assertEqual("release: v1\n", self.release())
        self.assertTrue(is_placed(self.roles / ROLE))
        self.assertTrue(provenance(self.roles / ROLE).endswith(PINNED_BY))
        self.assertRegex(lines[0], rf"^{ROLE}: {URL} .* @ v1\.0\.0 \(commit ")

    def test_an_unwritable_exclude_file_warns_but_never_fails_pull_or_clean(self):
        refused = OSError("read-only")
        with mock.patch.object(placement, "update_exclude", side_effect=refused):
            for run in (
                lambda: pull(None, self.roles, self.work),
                lambda: placement.clean(self.roles, self.work),
            ):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    lines = run()
                self.assertIn("[WARN] cannot update", stderr.getvalue())
                self.assertIn(ROLE, lines[0])
        self.assertEqual([f"{ROLE}: removed"], lines)
        self.assertFalse((self.roles / ROLE).exists())

    def test_host_list_pulls_the_pinned_role(self):
        pull(Path("localhost,"), self.roles, self.work)
        self.assertTrue(is_placed(self.roles / ROLE))

    def test_annotated_tag_is_checked_against_its_peeled_commit(self):
        self.pin("v2.0.0")
        pull(None, self.roles, self.work)
        self.assertEqual("release: v2\n", self.release())

    def test_tag_that_resolves_to_another_commit_stops_naming_both(self):
        pinned = "f" * 40
        self.pin("v1.0.0", pinned)
        with self.assertRaises(CustomRoleError) as refused:
            pull(None, self.roles, self.work)
        message = str(refused.exception)
        self.assertIn(ROLE, message)
        self.assertIn(self.commit_of("v1.0.0"), message)
        self.assertIn(pinned, message)
        self.assertEqual(
            ["web-app-nextcloud"], sorted(p.name for p in self.roles.iterdir())
        )

    def test_branch_as_version_is_refused(self):
        self.pin("feature", self.commit_of("feature"))
        with self.assertRaisesRegex(CustomRoleError, "'feature' is no release tag"):
            pull(None, self.roles, self.work)

    def test_branch_named_like_a_release_is_refused(self):
        git(self.repo, "branch", "v3.0.0", "feature")
        self.pin("v3.0.0", self.commit_of("feature"))
        with self.assertRaisesRegex(CustomRoleError, "'v3.0.0' names a branch"):
            pull(None, self.roles, self.work)
        self.assertFalse((self.roles / ROLE).exists())

    def test_current_pin_is_kept_without_fetching(self):
        pull(None, self.roles, self.work)
        with mock.patch.object(placement, "stage") as stage:
            lines = pull(None, self.roles, self.work)
        stage.assert_not_called()
        self.assertIn(f"{ROLE}: kept as placed", lines[0])

    def test_changed_pin_replaces_the_placed_role(self):
        pull(None, self.roles, self.work)
        self.pin("v2.0.0")
        pull(None, self.roles, self.work)
        self.assertEqual("release: v2\n", self.release())

    def test_pull_without_an_inventory_removes_nothing(self):
        checkout = local_role(self.root, OTHER)
        self.pull_inventory(
            {OTHER: declaration(str(checkout), None, f"ansible/roles/{OTHER}")},
            (OTHER,),
        )
        pull(None, self.roles, self.work)
        self.assertTrue(is_placed(self.roles / OTHER))
        self.assertTrue(is_placed(self.roles / ROLE))


class TestManifestPrecedence(_ManifestFixture, unittest.TestCase):
    def test_inventory_pin_overrides_the_manifest(self):
        self.pull_inventory({ROLE: declaration(URL, "v2.0.0")}, (ROLE,))
        self.assertEqual("release: v2\n", self.release())
        self.assertFalse(provenance(self.roles / ROLE).endswith(PINNED_BY))

    def test_pull_without_an_inventory_keeps_the_override(self):
        self.pull_inventory({ROLE: declaration(URL, "v2.0.0")}, (ROLE,))
        with mock.patch.object(placement, "stage") as stage:
            pull(None, self.roles, self.work)
        stage.assert_not_called()
        self.assertEqual("release: v2\n", self.release())

    def test_source_without_custom_overrides_a_pinned_role(self):
        source = declaration(URL, "v2.0.0")["source"]
        self.pull_inventory({ROLE: {"source": source}}, (ROLE,))
        self.assertEqual("release: v2\n", self.release())

    def test_pinned_group_needs_neither_custom_nor_source_in_the_inventory(self):
        self.pull_inventory({}, (ROLE,))
        self.assertEqual("release: v1\n", self.release())

    def test_inventory_pull_places_the_pinned_role_it_does_not_declare(self):
        self.pull_inventory({}, ())
        self.assertTrue(is_placed(self.roles / ROLE))

    def test_inventory_pull_restores_the_manifest_pin_after_an_override(self):
        self.pull_inventory({ROLE: declaration(URL, "v2.0.0")}, (ROLE,))
        self.pull_inventory({}, ())
        self.assertEqual("release: v1\n", self.release())
        self.assertTrue(provenance(self.roles / ROLE).endswith(PINNED_BY))


OFFICIAL = "web-app-demo"
OFFICIAL_URL = "https://example.invalid/acme/i8-role-demo.git"


class TestOfficialRolePull(_ManifestFixture, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        official = self.root / "official"
        write(official / "roles" / OFFICIAL / ROLE_FILE_META_MAIN, "galaxy_info: {}\n")
        write(
            official / "roles" / OFFICIAL / ROLE_FILE_VARS_MAIN,
            f"application_id: {OFFICIAL}\n",
        )
        git(official, "init", "-q", "-b", "main")
        git(official, "add", "-A")
        git(official, "commit", "-q", "-m", "v1")
        git(official, "tag", "v1.0.0")
        self.official_commit = git(official, "rev-parse", "HEAD").strip()
        redirect = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_1": f"url.{official}.insteadOf",
                "GIT_CONFIG_VALUE_1": OFFICIAL_URL,
            },
        )
        redirect.start()
        self.addCleanup(redirect.stop)

    def list_official(self, bundled: bool, commit: str | None = None) -> None:
        entry = {
            "url": OFFICIAL_URL,
            "version": "v1.0.0",
            "commit": commit or self.official_commit,
            "path": f"roles/{OFFICIAL}",
            "description": "Demo.",
            "infinito": {"version": "v17.0.0", "commit": "a" * 40},
            "license": "MIT",
            "maintainer": "acme",
            "status": "verified",
            "verified": {
                "run": "https://github.example/acme/i8-role-demo/actions/runs/1",
                "at": "2026-12-16",
                "jobs_sha256": "b" * 64,
            },
            "bundled": bundled,
        }
        manifest = self.roles.parent / MANIFEST_FILE
        manifest.unlink(missing_ok=True)
        write(manifest, json.dumps({OFFICIAL: entry}))

    def pull_quietly(self) -> str:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            pull(None, self.roles, self.work)
        return stderr.getvalue()

    def test_bundled_role_without_prefix_is_placed_without_a_warning(self):
        self.list_official(bundled=True)
        warnings = self.pull_quietly()
        self.assertTrue(is_placed(self.roles / OFFICIAL))
        self.assertTrue(provenance(self.roles / OFFICIAL).endswith(PINNED_BY))
        self.assertEqual("", warnings)

    def test_a_kept_role_gets_its_exclude_line_back(self):
        self.list_official(bundled=True)
        git(self.roles.parent, "init", "-q")
        exclude = self.roles.parent / ".git" / "info" / "exclude"
        self.pull_quietly()
        exclude.write_text("", encoding="utf-8")
        with mock.patch.object(placement, "stage") as stage:
            self.pull_quietly()
        stage.assert_not_called()
        with exclude.open(encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual([f"/roles/{OFFICIAL}/"], lines)

    def test_unbundled_role_is_never_pulled(self):
        self.list_official(bundled=False)
        self.pull_quietly()
        self.assertFalse((self.roles / OFFICIAL).exists())

    def test_unbundled_role_is_not_pulled_when_no_inventory_names_it(self):
        self.list_official(bundled=False)
        self.pull_inventory({}, ())
        self.assertFalse((self.roles / OFFICIAL).exists())

    def test_naming_an_unbundled_role_pulls_it_at_the_pinned_commit(self):
        self.list_official(bundled=False)
        self.pull_inventory({}, (OFFICIAL,))
        self.assertTrue(is_placed(self.roles / OFFICIAL))
        self.assertTrue(provenance(self.roles / OFFICIAL).endswith(PINNED_BY))
        self.assertIn(
            f"(commit {self.official_commit})", provenance(self.roles / OFFICIAL)
        )

    def test_an_unbundled_role_whose_pin_moved_is_refused(self):
        self.list_official(bundled=False, commit="f" * 40)
        with self.assertRaises(CustomRoleError):
            self.pull_inventory({}, (OFFICIAL,))
        self.assertFalse((self.roles / OFFICIAL).exists())

    def test_custom_or_source_on_an_unbundled_name_collides(self):
        self.list_official(bundled=False)
        source = {"url": OFFICIAL_URL, "version": "v1.0.0", "path": f"roles/{OFFICIAL}"}
        for applications in (
            {OFFICIAL: {"custom": True, "source": source}},
            {OFFICIAL: {"source": source}},
        ):
            with (
                self.subTest(keys=sorted(applications[OFFICIAL])),
                self.assertRaisesRegex(
                    CustomRoleError, f"declare the plain name {OFFICIAL}"
                ),
            ):
                self.pull_inventory(applications, (OFFICIAL,))
            self.assertFalse((self.roles / OFFICIAL).exists())

    def test_deprecated_role_warns_exactly_once(self):
        warnings = self.pull_quietly()
        self.assertEqual(1, warnings.count(f"{ROLE}: the web-app-cst- prefix"))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.pull_inventory({}, (ROLE,))
        self.assertEqual(1, stderr.getvalue().count(f"{ROLE}: the web-app-cst- prefix"))

    def test_marker_of_an_older_registry_name_is_still_replaced(self):
        pull(None, self.roles, self.work)
        marker = self.roles / ROLE / MARKER_FILE
        with marker.open(encoding="utf-8") as handle:
            text = handle.read()
        marker.write_text(
            text.replace(PINNED_BY, "pinned by meta/custom_roles.yml"),
            encoding="utf-8",
        )
        self.pin("v2.0.0")
        pull(None, self.roles, self.work)
        self.assertEqual("release: v2\n", self.release())


class TestManifestPullOnReadOnlyCheckout(_ManifestFixture, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        pull(None, self.roles, self.work)
        shutil.rmtree(self.work.parent)
        core = self.roles.parent
        for directory in (core, self.roles):
            self.addCleanup(directory.chmod, stat.S_IMODE(directory.stat().st_mode))
            directory.chmod(0o555)

    def assert_no_write(self, lines: list[str]) -> None:
        self.assertEqual(1, len(lines))
        self.assertIn(f"{ROLE}: kept as placed", lines[0])
        self.assertFalse(self.work.parent.exists())
        self.assertEqual("release: v1\n", self.release())

    def test_inventory_pull_keeps_the_pinned_role_without_a_work_directory(self):
        with mock.patch.object(placement, "stage") as stage:
            lines = self.pull_inventory({}, (ROLE,))
        stage.assert_not_called()
        self.assert_no_write(lines)

    def test_pull_without_an_inventory_keeps_the_pinned_role_without_a_work_directory(
        self,
    ):
        with mock.patch.object(placement, "stage") as stage:
            lines = pull(None, self.roles, self.work)
        stage.assert_not_called()
        self.assert_no_write(lines)


if __name__ == "__main__":
    unittest.main()
