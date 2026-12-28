# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from cli.administration.roles.declaration import Source, read_declarations

from ._fixtures import declaration, inventory, roles_dir, write

OFFICIAL = "web-app-demo"
DEPRECATED = "web-app-cst-demo"
IN_TREE = "web-app-nextcloud"
FORK_URL = "https://example.invalid/walle/i8-role-demo.git"
COMMIT = "89abcdef0123456789abcdef0123456789abcdef"


def _registered(name: str) -> Source:
    return Source(
        "https://example.invalid/acme/i8-role-demo.git",
        "v1.0.0",
        f"ansible/roles/{name}",
        "0123456789abcdef0123456789abcdef01234567",
    )


def _fork(**fields: object) -> dict:
    return {"fork": {"url": FORK_URL, "version": "v1.1.0", **fields}}


class _ForkFixture:
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.roles = roles_dir(self.root, IN_TREE)
        self.listed = OFFICIAL
        self.bundled = True
        self.groups: list[str] = []

    def read_file(self, path: Path):
        listed = {self.listed: _registered(self.listed)}
        pinned, unbundled = (listed, {}) if self.bundled else ({}, listed)
        return read_declarations(path, self.roles, pinned, listed, unbundled)

    def read(self, applications: dict):
        base = Path(tempfile.mkdtemp(dir=self.root))
        return self.read_file(inventory(base, self.groups, applications))

    def assert_refused(self, applications: dict, *messages: str) -> None:
        declared, errors = self.read(applications)
        self.assertEqual({}, declared)
        self.assertEqual(list(messages), errors)


class TestWhichRolesMayBeForked(_ForkFixture, unittest.TestCase):
    def test_a_bundled_role_runs_from_the_fork_at_the_registry_path(self):
        for name in (OFFICIAL, DEPRECATED):
            with self.subTest(name=name):
                self.listed = name
                declared, errors = self.read({name: _fork()})
                self.assertEqual([], errors)
                self.assertEqual(
                    {
                        name: Source(
                            FORK_URL,
                            "v1.1.0",
                            f"ansible/roles/{name}",
                            replaces=_registered(name),
                        )
                    },
                    declared,
                )

    def test_an_unbundled_role_runs_from_the_fork_once_a_host_joins_its_group(self):
        self.bundled = False
        self.groups = [OFFICIAL]
        declared, errors = self.read({OFFICIAL: _fork()})
        self.assertEqual([], errors)
        self.assertEqual(FORK_URL, declared[OFFICIAL].url)

    def test_the_fork_of_an_unbundled_role_without_a_host_places_nothing(self):
        self.bundled = False
        self.assertEqual(({}, []), self.read({OFFICIAL: _fork()}))

    def test_a_role_inside_core_is_refused_and_points_at_a_fork_of_core(self):
        self.assert_refused(
            {IN_TREE: _fork()},
            f"{IN_TREE}: applications.{IN_TREE}.fork names a role inside core, and "
            "only a role meta/official_roles.yml lists runs from a fork of its own; "
            f"change roles/{IN_TREE} in a fork of core and deploy from that checkout",
        )

    def test_a_private_role_is_refused_and_points_at_its_source(self):
        name = "web-app-private"
        source = declaration(FORK_URL, path=f"roles/{name}")
        refusal = (
            f"{name}: applications.{name}.fork needs a role meta/official_roles.yml "
            f"lists, and it lists no {name}; a private role names its repository "
            f"under applications.{name}.source beside custom: true, otherwise check "
            "the name"
        )
        for block in (_fork(), {**source, **_fork()}):
            with self.subTest(keys=sorted(block)):
                self.assert_refused({name: block}, refusal)

    def test_a_refused_fork_of_a_deprecated_name_is_the_only_error(self):
        self.listed = "web-app-other"
        self.groups = [DEPRECATED]
        _declared, errors = self.read({DEPRECATED: _fork()})
        self.assertEqual(1, len(errors))
        self.assertIn(f"it lists no {DEPRECATED}", errors[0])


class TestCustomAndSourceStayRefused(_ForkFixture, unittest.TestCase):
    def test_the_refusal_of_custom_or_source_names_fork_as_the_way(self):
        source = declaration(FORK_URL, path=f"roles/{OFFICIAL}")
        for block in (source, {"source": source["source"]}):
            for bundled in (True, False):
                with self.subTest(keys=sorted(block), bundled=bundled):
                    self.bundled = bundled
                    _declared, errors = self.read({OFFICIAL: block})
                    self.assertEqual(1, len(errors))
                    self.assertIn("wins over an inventory custom or source", errors[0])
                    self.assertIn(
                        "to run your own fork of it, name the fork under "
                        f"applications.{OFFICIAL}.fork instead",
                        errors[0],
                    )

    def test_a_fork_beside_custom_or_source_is_refused(self):
        for name in (OFFICIAL, DEPRECATED):
            source = declaration(FORK_URL, path=f"roles/{name}")
            for block in (source, {"source": source["source"]}, {"custom": "{{ x }}"}):
                with self.subTest(name=name, keys=sorted(block)):
                    self.listed = name
                    self.assert_refused(
                        {name: {**block, **_fork()}},
                        f"{name}: applications.{name}.fork excludes custom and "
                        "source; keep fork alone to run your fork of the official "
                        "role",
                    )

    def test_custom_false_leaves_the_fork_alone(self):
        _declared, errors = self.read({OFFICIAL: {"custom": False, **_fork()}})
        self.assertEqual([], errors)


class TestForkIsReadAsStrictlyAsSource(_ForkFixture, unittest.TestCase):
    prefix = f"{OFFICIAL}: applications.{OFFICIAL}.fork"

    def test_each_malformed_value_is_refused_naming_its_field(self):
        for value, message in (
            ({"url": "{{ url }}"}, ".url holds a Jinja expression"),
            ({"url": "http://example.invalid/demo.git"}, ".url is neither a Git URL"),
            ({"url": 7}, ".url must be a non-empty string"),
            ({"version": 1.1}, ".version must be a non-empty string"),
            ({"tag": "v1"}, ".tag is not a fork field; known are url, version"),
            (
                {"path": f"roles/{OFFICIAL}"},
                ".path is not a fork field; known are url, version",
            ),
        ):
            with self.subTest(value=value):
                declared, errors = self.read({OFFICIAL: _fork(**value)})
                self.assertEqual({}, declared)
                self.assertEqual(1, len(errors))
                self.assertIn(f"{self.prefix}{message}", errors[0])

    def test_a_missing_field_is_named(self):
        for fork, message in (
            ({"version": "v1.1.0"}, ".url is missing"),
            ({"url": None, "version": COMMIT}, ".url is missing"),
            ({"url": FORK_URL}, ".version is missing"),
            ({"url": FORK_URL, "version": None}, ".version is missing"),
            (None, " is missing"),
            ("v1.1.0", " must be a mapping of url, version"),
        ):
            with self.subTest(fork=fork):
                self.assert_refused(
                    {OFFICIAL: {"fork": fork}}, f"{self.prefix}{message}"
                )

    def test_credentials_in_the_address_are_refused_without_echoing_them(self):
        url = "https://walle:s3cr3t@example.invalid/walle/i8-role-demo.git"
        declared, errors = self.read({OFFICIAL: _fork(url=url)})
        self.assertEqual({}, declared)
        self.assertIn(f"{self.prefix}.url embeds credentials", errors[0])
        self.assertNotIn("s3cr3t", "\n".join(errors))

    def test_only_a_release_tag_or_a_full_commit_is_a_version(self):
        sha256 = "0123456789abcdef" * 4
        for version in ("latest", "main", "v1.1", "v1.1.0-rc.1", COMMIT[:12], sha256):
            with self.subTest(version=version):
                self.assert_refused(
                    {OFFICIAL: _fork(version=version)},
                    f"{self.prefix}.version '{version}' is neither a release tag "
                    "vX.Y.Z nor a full 40-hex commit SHA",
                )

    def test_a_full_commit_is_a_version(self):
        declared, errors = self.read({OFFICIAL: _fork(version=COMMIT)})
        self.assertEqual([], errors)
        self.assertTrue(declared[OFFICIAL].commit)

    def test_a_local_directory_needs_no_version(self):
        declared, errors = self.read({OFFICIAL: {"fork": {"url": str(self.root)}}})
        self.assertEqual([], errors)
        self.assertEqual(
            Source(str(self.root), None, f"ansible/roles/{OFFICIAL}"),
            replace(declared[OFFICIAL], replaces=None),
        )

    def test_a_tagged_value_is_refused_naming_the_tag(self):
        base = self.root / "tagged"
        write(
            base / "host_vars/localhost.yml",
            f"applications:\n  {OFFICIAL}:\n    fork:\n      url: {FORK_URL}\n"
            "      version: !unsafe v1.1.0\n",
        )
        declared, errors = self.read_file(write(base / "devices.yml", "all: {}\n"))
        self.assertEqual({}, declared)
        self.assertEqual(
            [f"{self.prefix}.version holds a !unsafe value; the pull never renders it"],
            errors,
        )

    def test_two_files_that_disagree_are_refused(self):
        base = self.root / "split"
        path = inventory(base, [], {OFFICIAL: _fork()})
        other = write(
            base / "group_vars/all.yml",
            json.dumps({"applications": {OFFICIAL: _fork(version="v1.2.0")}}),
        )
        _declared, errors = self.read_file(path)
        files = f"{other}, {base / 'host_vars/localhost.yml'}"
        self.assertEqual([f"{self.prefix} differs between {files}"], errors)


if __name__ == "__main__":
    unittest.main()
