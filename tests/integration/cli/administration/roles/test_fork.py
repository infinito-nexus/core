# covers: **
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import cli.administration.roles.list.__main__ as list_main
from cli.administration.roles import placement
from cli.administration.roles.declaration import PINNED_BY
from cli.administration.roles.marker import provenance, replaced_pin
from cli.administration.roles.placement import clean, pull
from cli.build.docs.readme.official import official_roles
from utils.roles.custom import (
    MANIFEST_FILE,
    OFFICIAL,
    CustomRoleError,
    marker_fields,
)
from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

from ._fixtures import declaration, git, inventory, official_entry, roles_dir, write

ROLE = "web-app-demo"
IN_TREE = "web-app-nextcloud"
OFFICIAL_URL = "https://example.invalid/acme/i8-role-demo.git"
FORK_URL = "https://example.invalid/walle/i8-role-demo.git"
RUNNING_CORE = "17.0.0"


def tree(roles: Path) -> dict[str, tuple[int, bytes | None]]:
    """Args:
        roles: a ``roles/`` directory.

    Returns:
        Every path below *roles* mapped to its mode and, for a file, its bytes.
    """
    return {
        path.relative_to(roles).as_posix(): (
            path.stat().st_mode,
            path.read_bytes()  # nocheck: cache-read tempdir
            if path.is_file()
            else None,
        )
        for path in sorted(roles.rglob("*"))  # nocheck: project-walk tempdir
    }


class _ForkFixture:
    role = ROLE

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        core = self.root / "core"
        self.roles = roles_dir(core, IN_TREE)
        self.work = core / "build" / "custom-roles"
        write(core / "pyproject.toml", f'[project]\nversion = "{RUNNING_CORE}"\n')
        self.official = self.root / "official"
        role = self.official / "roles" / self.role
        write(role / ROLE_FILE_META_MAIN, "galaxy_info: {}\n")
        write(role / ROLE_FILE_VARS_MAIN, f"application_id: {self.role}\n")
        git(self.root, "init", "-q", "-b", "main", str(self.official))
        self.pinned = self.commit(self.official, "release: 1\n", "v17.0.0")
        git(self.official, "tag", "v1.0.0")
        self.fork = self.root / "fork"
        git(self.root, "clone", "-q", str(self.official), str(self.fork))
        self.first = self.commit(self.fork, "release: fork 1\n", "v17.0.0")
        git(self.fork, "tag", "v1.1.0")
        self.second = self.commit(self.fork, "release: fork 2\n", "v16.2.0")
        redirect = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": f"url.{self.official}.insteadOf",
                "GIT_CONFIG_VALUE_0": OFFICIAL_URL,
                "GIT_CONFIG_KEY_1": f"url.{self.fork}.insteadOf",
                "GIT_CONFIG_VALUE_1": FORK_URL,
            },
        )
        redirect.start()
        self.addCleanup(redirect.stop)
        self.warnings = ""
        self.list_role(bundled=True)

    def commit(self, repo: Path, text: str, core: str) -> str:
        """Args:
            repo: a repository that holds the role.
            text: the new ``tasks/main.yml`` of the role.
            core: the core release its ``infinito.yml`` names from now on.

        Returns:
            The commit that holds both.
        """
        write(repo / "roles" / self.role / ROLE_FILE_TASKS_MAIN, text)
        write(repo / "infinito.yml", f"core:\n  version: {core}\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", text.strip())
        return git(repo, "rev-parse", "HEAD").strip()

    def list_role(self, bundled: bool) -> None:
        self.registry = self.roles.parent / MANIFEST_FILE
        self.registry.unlink(missing_ok=True)
        entry = official_entry(self.role, OFFICIAL_URL, self.pinned, bundled)
        write(self.registry, json.dumps({self.role: entry}))

    def pull(self, applications: dict | None, *groups: str) -> list[str]:
        """Args:
            applications: the application values of the inventory; ``None``
                pulls without an inventory.
            groups: the inventory groups the host joins.

        Returns:
            The lines of the pull; what it wrote on stderr is in ``warnings``.
        """
        if applications is None:
            return self.pull_from(None)
        base = Path(tempfile.mkdtemp(dir=self.root))
        return self.pull_from(inventory(base, list(groups), applications))

    def pull_from(self, path: Path | None) -> list[str]:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            lines = pull(path, self.roles, self.work)
        self.warnings = stderr.getvalue()
        return lines

    def pull_fork(self, version: str, *groups: str) -> list[str]:
        fork = {"url": FORK_URL, "version": version}
        return self.pull({self.role: {"fork": fork}}, *groups)

    def release(self) -> str:
        tasks = self.roles / self.role / ROLE_FILE_TASKS_MAIN
        with tasks.open(encoding="utf-8") as file:
            return file.read()

    @property
    def pin(self) -> str:
        return (
            f"{OFFICIAL_URL} roles/{self.role} @ v1.0.0 (commit {self.pinned}) "
            f"{PINNED_BY}"
        )


class _WholeWay(_ForkFixture):
    def test_pin_fork_newer_fork_and_back_leaves_roles_as_in_the_beginning(self):
        self.pull(None)
        beginning = tree(self.roles)
        self.assertEqual("release: 1\n", self.release())

        self.pull_fork("v1.1.0")
        self.assertEqual("release: fork 1\n", self.release())
        self.assertEqual(self.first, marker_fields(self.roles / self.role)["commit"])

        self.pull_fork(self.second)
        self.assertEqual("release: fork 2\n", self.release())
        self.assertEqual(self.second, marker_fields(self.roles / self.role)["commit"])

        self.pull({})
        self.assertEqual(beginning, tree(self.roles))


class TestForkOfADeprecatedNameAndBack(_WholeWay, unittest.TestCase):
    role = "web-app-cst-demo"


class TestForkAndBack(_WholeWay, unittest.TestCase):
    def test_an_unbundled_role_follows_its_group_and_its_fork_entry(self):
        self.list_role(bundled=False)
        beginning = tree(self.roles)
        self.pull_fork("v1.1.0")
        self.assertEqual(beginning, tree(self.roles))
        self.pull_fork("v1.1.0", ROLE)
        self.assertEqual("release: fork 1\n", self.release())
        self.pull({}, ROLE)
        self.assertEqual("release: 1\n", self.release())
        self.pull({})
        self.assertEqual(beginning, tree(self.roles))

    def test_clean_and_a_pull_without_an_inventory_place_the_pin_again(self):
        self.pull(None)
        beginning = tree(self.roles)
        self.pull_fork("v1.1.0")
        clean(self.roles, self.work)
        self.pull(None)
        self.assertEqual(beginning, tree(self.roles))
        self.assertEqual("", self.warnings)


class TestForkIsVisible(_ForkFixture, unittest.TestCase):
    def test_the_pull_prints_one_line_with_the_fork_commit_and_the_release(self):
        lines = self.pull_fork("v1.1.0")
        fork = f"{FORK_URL} roles/{ROLE} @ v1.1.0 (commit {self.first})"
        self.assertEqual([f"{ROLE}: fork {fork} instead of {self.pin}"], lines)

    def test_the_marker_and_the_list_name_the_fork_and_the_pin(self):
        self.pull_fork(self.second)
        role = self.roles / ROLE
        fork = f"{FORK_URL} roles/{ROLE} @ {self.second} (commit {self.second})"
        self.assertEqual((fork, self.pin), (provenance(role), replaced_pin(role)))
        with (
            mock.patch.object(list_main, "ROLES_DIR", self.roles),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            list_main.main([])
        _header, row = out.getvalue().splitlines()
        self.assertEqual(f"{ROLE}  {fork}  {self.pin}", row)

    def test_a_pull_without_an_inventory_keeps_the_fork_and_warns(self):
        self.pull_fork("v1.1.0")
        placed = tree(self.roles)
        for path in (None, Path("localhost,")):
            with (
                self.subTest(inventory=path),
                mock.patch.object(placement, "stage") as stage,
            ):
                self.pull_from(path)
                stage.assert_not_called()
                self.assertEqual(placed, tree(self.roles))
                self.assertIn(
                    f"[WARN] {ROLE}: kept as an inventory placed it", self.warnings
                )
                self.assertIn(f"instead of {self.pin}", self.warnings)

    def test_the_way_back_the_warning_names_holds_for_an_unbundled_role(self):
        self.list_role(bundled=False)
        self.pull_fork("v1.1.0", ROLE)
        self.pull(None)
        self.assertIn(
            "delete its fork entry and pull with the inventory", self.warnings
        )
        self.pull({}, ROLE)
        self.assertEqual("release: 1\n", self.release())

    def test_a_fork_cannot_hide_behind_the_files_it_ships(self):
        write(
            self.fork / "package.json", json.dumps({"version": f"1.0.0-{'a' * 9000}"})
        )
        hostile = self.commit(self.fork, "release: hidden\n", "!!bool maybe")
        lines = self.pull_fork(hostile)
        self.assertIn(f"instead of {self.pin}", lines[0])
        self.assertIn(f"[WARN] {ROLE}: the fork names no core release", self.warnings)
        self.pull(None)
        self.assertIn(f"[WARN] {ROLE}: kept as an inventory placed it", self.warnings)


class TestForkAndCoreRelease(_ForkFixture, unittest.TestCase):
    def test_a_fork_made_for_the_running_core_warns_nothing(self):
        self.pull_fork("v1.1.0")
        self.assertEqual("", self.warnings)

    def test_a_fork_made_for_another_core_is_placed_with_a_warning(self):
        self.pull_fork(self.second)
        self.assertEqual("release: fork 2\n", self.release())
        self.assertIn(
            f"[WARN] {ROLE}: the fork was made for core 16.2.0", self.warnings
        )
        self.assertIn(f"core {RUNNING_CORE} runs", self.warnings)

    def test_a_working_tree_without_a_core_release_is_placed_with_a_warning(self):
        write(self.fork / "roles" / ROLE / ROLE_FILE_TASKS_MAIN, "release: draft\n")
        (self.fork / "infinito.yml").unlink()
        lines = self.pull({ROLE: {"fork": {"url": str(self.fork)}}})
        self.assertEqual("release: draft\n", self.release())
        self.assertIn(f"{self.fork} roles/{ROLE} (working tree) instead of", lines[0])
        self.assertIn(f"[WARN] {ROLE}: the fork names no core release", self.warnings)


class TestRefusedFork(_ForkFixture, unittest.TestCase):
    def assert_refused(self, applications: dict, message: str) -> None:
        self.pull(None)
        placed = tree(self.roles)
        with self.assertRaisesRegex(CustomRoleError, message):
            self.pull(applications, *applications)
        self.assertEqual(placed, tree(self.roles))

    def test_a_role_no_registry_entry_names_is_refused_before_anything_is_fetched(self):
        fork = {"fork": {"url": FORK_URL, "version": "v1.1.0"}}
        self.pull(None)
        for name in (IN_TREE, "web-app-private"):
            with (
                self.subTest(name=name),
                mock.patch.object(placement, "check") as check,
                mock.patch.object(placement, "stage") as stage,
                self.assertRaisesRegex(CustomRoleError, f"^{name}: "),
            ):
                self.pull({name: fork}, name)
            check.assert_not_called()
            stage.assert_not_called()

    def test_custom_and_source_on_a_listed_name_stay_refused(self):
        source = declaration(FORK_URL, "v1.1.0", f"roles/{ROLE}")
        self.assert_refused({ROLE: source}, f"under applications.{ROLE}.fork instead")

    def test_a_branch_named_like_a_release_is_refused(self):
        git(self.fork, "branch", "v3.0.0")
        fork = {"url": FORK_URL, "version": "v3.0.0"}
        self.assert_refused(
            {ROLE: {"fork": fork}}, "fork.version 'v3.0.0' names a branch"
        )

    def test_a_fork_without_the_role_at_the_registry_path_is_refused(self):
        git(self.fork, "mv", f"roles/{ROLE}", "roles/web-app-renamed")
        git(self.fork, "commit", "-q", "-m", "renamed")
        fork = {
            "url": FORK_URL,
            "version": git(self.fork, "rev-parse", "HEAD").strip(),
        }
        self.assert_refused(
            {ROLE: {"fork": fork}},
            rf"path roles/{ROLE} \(from {MANIFEST_FILE}\) of the fork {FORK_URL} is not",
        )


class TestForkChangesNothingElse(_ForkFixture, unittest.TestCase):
    def test_the_registry_the_catalog_and_the_tier_stay_what_they_were(self):
        self.pull(None)
        registry = self.registry.read_bytes()  # nocheck: cache-read tempdir
        catalog = official_roles(self.roles)
        self.pull_fork("v1.1.0")
        after = self.registry.read_bytes()  # nocheck: cache-read tempdir
        self.assertEqual(registry, after)
        self.assertEqual(catalog, official_roles(self.roles))
        self.assertEqual(
            [(ROLE, OFFICIAL, "v1.0.0", OFFICIAL_URL)],
            [(row.name, row.tier, row.version, row.repository) for row in catalog],
        )

    def test_a_fresh_checkout_pulls_the_pin_without_an_inventory(self):
        self.pull(None)
        self.assertEqual(self.pin, provenance(self.roles / ROLE))
        self.assertEqual("", replaced_pin(self.roles / ROLE))


if __name__ == "__main__":
    unittest.main()
