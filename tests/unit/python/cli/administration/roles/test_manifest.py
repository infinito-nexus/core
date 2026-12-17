# covers: ansible.cfg meta/categories.yml meta/custom_roles.yml meta/distros.yml roles/**
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cli.administration.roles.declaration import Source
from cli.administration.roles.manifest import Registry, read_manifest
from cli.administration.roles.marker import MARKER_FILE, marker_text
from utils.cache import PROJECT_ROOT
from utils.roles.custom import MANIFEST_FILE, RELEASE_TAG

from ._fixtures import ROLE, ROLE_PATH, roles_dir, write

URL = "https://github.com/acme/widgets.git"
SHA = "7dec9a5f944c6afebc088e986a6f3b3d33496c2d"


def entry(**overrides: object) -> dict:
    """Args:
        overrides: fields to replace; a ``None`` value leaves the field out.

    Returns:
        A complete manifest entry for ``ROLE`` with *overrides* applied.
    """
    fields = {"url": URL, "version": "v1.0.0", "commit": SHA, "path": ROLE_PATH}
    fields.update(overrides)
    return {name: value for name, value in fields.items() if value is not None}


class _ManifestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.roles = roles_dir(self.root, "web-app-nextcloud")
        self.manifests = 0

    def read(self, data: object) -> tuple[dict[str, Source], list[str]]:
        registry, errors = self.read_registry(data)
        return registry.pinned, errors

    def read_registry(self, data: object) -> tuple[Registry, list[str]]:
        self.manifests += 1
        manifest = write(
            self.root / f"checkout-{self.manifests}" / MANIFEST_FILE, json.dumps(data)
        )
        return read_manifest(manifest, self.roles)

    def assert_refused(self, data: object, *fragments: str) -> None:
        pinned, errors = self.read(data)
        message = "\n".join(errors)
        for fragment in fragments:
            self.assertIn(fragment, message)
        self.assertEqual({}, pinned)


class TestReadManifest(_ManifestCase):
    def test_checked_in_manifest_is_valid(self):
        registry, errors = read_manifest(
            PROJECT_ROOT / MANIFEST_FILE, PROJECT_ROOT / "roles"
        )
        self.assertEqual([], errors)
        cosmos = registry.pinned["web-app-cst-cosmos"]
        self.assertEqual(
            "https://github.com/kevinveenbirkenbach/cosmos.git", cosmos.url
        )
        self.assertRegex(cosmos.version, RELEASE_TAG)
        self.assertRegex(cosmos.pinned_commit, r"\A[0-9a-f]{40}\Z")
        self.assertEqual("ansible/roles/web-app-cst-cosmos", cosmos.path)

    def test_valid_entry_is_read_with_its_commit(self):
        pinned, errors = self.read({ROLE: entry()})
        self.assertEqual([], errors)
        self.assertEqual({ROLE: Source(URL, "v1.0.0", ROLE_PATH, SHA)}, pinned)

    def test_missing_manifest_pins_nothing(self):
        registry, errors = read_manifest(self.root / "absent.yml", self.roles)
        self.assertEqual(
            ([], {}, frozenset()), (errors, registry.pinned, registry.listed)
        )

    def test_missing_field_names_role_and_field(self):
        for field in ("url", "version", "commit", "path"):
            with self.subTest(field=field):
                self.assert_refused(
                    {ROLE: entry(**{field: None})},
                    f"{ROLE}: {MANIFEST_FILE} {ROLE}.{field} is missing",
                )

    def test_release_tag_without_v_is_read(self):
        pinned, errors = self.read({ROLE: entry(version="1.0.0")})
        self.assertEqual([], errors)
        self.assertEqual("1.0.0", pinned[ROLE].version)

    def test_version_other_than_a_release_tag_is_refused(self):
        for version in ("latest", SHA, "v1.0.0-rc.1", "v1.0", "release-1.0.0"):
            with self.subTest(version=version):
                self.assert_refused(
                    {ROLE: entry(version=version)},
                    f"{ROLE}.version '{version}' is no release tag vX.Y.Z",
                )

    def test_short_commit_is_refused(self):
        self.assert_refused(
            {ROLE: entry(commit=SHA[:12])}, f"{ROLE}.commit must be the full 40-hex"
        )

    def test_url_with_credentials_is_refused_without_echoing_it(self):
        for url in (
            "https://deploy:s3cr3t@github.com/acme/widgets.git",
            "https://ghp_s3cr3t@github.com/acme/widgets.git",
        ):
            with self.subTest(url=url.split("@", 1)[1]):
                pinned, errors = self.read({ROLE: entry(url=url)})
                message = "\n".join(errors)
                self.assertIn(f"{ROLE}.url embeds credentials", message)
                self.assertNotIn("s3cr3t", message)
                self.assertEqual({}, pinned)

    def test_url_other_than_public_https_is_refused(self):
        for url in (
            "git@github.com:acme/widgets.git",
            "ssh://git@github.com/acme/widgets.git",
            "http://github.com/acme/widgets.git",
            str(self.root),
        ):
            with self.subTest(url=url):
                self.assert_refused(
                    {ROLE: entry(url=url)}, f"{ROLE}.url must be the https URL"
                )

    def test_unknown_field_is_refused(self):
        self.assert_refused(
            {ROLE: entry(tag="v1")}, f"{ROLE}.tag is not a source field"
        )

    def test_jinja_is_refused(self):
        self.assert_refused(
            {ROLE: entry(commit="{{ pin }}")}, f"{ROLE}.commit holds a Jinja expression"
        )

    def test_path_naming_another_directory_is_refused(self):
        self.assert_refused(
            {ROLE: entry(path="ansible/roles/web-app-demo")},
            "core never renames a role",
        )

    def test_entity_name_of_an_in_tree_role_is_refused(self):
        _pinned, errors = self.read(
            {"web-app-cst-nextcloud": entry(path="roles/web-app-cst-nextcloud")}
        )
        self.assertIn(
            "web-app-cst-nextcloud: entity name 'nextcloud' collides with the "
            "in-tree role web-app-nextcloud",
            "\n".join(errors),
        )

    def test_manifest_that_is_no_mapping_is_refused(self):
        self.assert_refused([ROLE], f"{MANIFEST_FILE} must map")

    def test_deprecated_entry_is_listed_and_pulled_without_registry_fields(self):
        registry, errors = self.read_registry({ROLE: entry()})
        self.assertEqual([], errors)
        self.assertEqual(frozenset({ROLE}), registry.listed)
        self.assertIn(ROLE, registry.pinned)

    def test_registry_field_on_a_deprecated_entry_is_still_checked(self):
        self.assert_refused(
            {ROLE: entry(status="green")}, f"{ROLE}.status 'green' is none of"
        )


OFFICIAL = "web-app-demo"
OFFICIAL_PATH = f"roles/{OFFICIAL}"
CORE_SHA = "89abcdef0123456789abcdef0123456789abcdef"
JOBS = "ab" * 32


def official(**overrides: object) -> dict:
    """Args:
        overrides: fields to replace; a ``None`` value leaves the field out.

    Returns:
        A complete registry entry for ``OFFICIAL`` with *overrides* applied.
    """
    fields = {
        **entry(path=OFFICIAL_PATH),
        "description": "Demo application.",
        "infinito": {"version": "v17.0.0", "commit": CORE_SHA},
        "license": "MIT",
        "maintainer": "infinito-nexus",
        "status": "verified",
        "verified": {
            "run": "https://github.com/acme/i8-role-demo/actions/runs/1",  # nocheck: url
            "at": "2026-12-16",
            "jobs_sha256": JOBS,
        },
        "bundled": True,
    }
    fields.update(overrides)
    return {name: value for name, value in fields.items() if value is not None}


class TestOfficialEntry(_ManifestCase):
    def test_complete_entry_without_prefix_is_pulled(self):
        registry, errors = self.read_registry({OFFICIAL: official()})
        self.assertEqual([], errors)
        self.assertEqual(
            {OFFICIAL: Source(URL, "v1.0.0", OFFICIAL_PATH, SHA)}, registry.pinned
        )

    def test_name_without_a_category_is_refused_naming_the_fix(self):
        name = "quality-check"
        self.assert_refused(
            {name: official(path=f"roles/{name}")},
            f"{name}: '{name}' starts with no role category",
            "rename it to <category>-<entity>",
        )

    def test_name_breaking_the_convention_is_refused(self):
        name = "web-app-a_b_c"
        self.assert_refused(
            {name: official(path=f"roles/{name}")}, f"{name}: ", "naming convention"
        )

    def test_unbundled_entry_is_listed_but_never_pulled(self):
        registry, errors = self.read_registry({OFFICIAL: official(bundled=False)})
        self.assertEqual([], errors)
        self.assertEqual({}, registry.pinned)
        self.assertEqual(frozenset({OFFICIAL}), registry.listed)

    def test_registry_fields_of_a_valid_entry_are_kept_without_source_fields(self):
        registry, errors = self.read_registry({OFFICIAL: official(bundled=False)})
        self.assertEqual([], errors)
        expected = {
            name: value
            for name, value in official(bundled=False).items()
            if name not in ("url", "version", "commit", "path")
        }
        self.assertEqual({OFFICIAL: expected}, registry.fields)

    def test_refused_entry_keeps_no_registry_fields(self):
        registry, _errors = self.read_registry({OFFICIAL: official(status="green")})
        self.assertEqual({}, registry.fields)

    def test_unquoted_yaml_date_is_accepted(self):
        text = json.dumps({OFFICIAL: official()}).replace('"2026-12-16"', "2026-12-16")
        manifest = write(self.root / "yaml-date" / MANIFEST_FILE, text)
        registry, errors = read_manifest(manifest, self.roles)
        self.assertEqual([], errors)
        self.assertIn(OFFICIAL, registry.pinned)

    def test_missing_registry_field_names_role_and_field(self):
        for field in (
            "description",
            "infinito",
            "license",
            "maintainer",
            "status",
            "verified",
            "bundled",
        ):
            with self.subTest(field=field):
                self.assert_refused(
                    {OFFICIAL: official(**{field: None})},
                    f"{OFFICIAL}: {MANIFEST_FILE} {OFFICIAL}.{field} is missing",
                )

    def test_malformed_registry_field_names_role_and_field(self):
        verified = official()["verified"]
        cases = {
            "status": ({"status": "green"}, "status 'green' is none of"),
            "license": ({"license": "WTFPL-9"}, "license 'WTFPL-9' is no SPDX id"),
            "bundled": ({"bundled": "yes"}, "bundled must be true or false"),
            "description": ({"description": " "}, "description must be a non-empty"),
            "infinito.version": (
                {"infinito": {"version": "main", "commit": CORE_SHA}},
                "infinito.version must be the core release tag",
            ),
            "infinito.commit": (
                {"infinito": {"version": "v17.0.0", "commit": "abc"}},
                "infinito.commit must be the full 40-hex",
            ),
            "infinito.extra": (
                {"infinito": {"version": "v17.0.0", "commit": CORE_SHA, "x": 1}},
                "infinito.x is not a field",
            ),
            "verified.run": (
                {"verified": {**verified, "run": "http://example.invalid/1"}},
                "verified.run must be the https URL",
            ),
            "verified.at": (
                {"verified": {**verified, "at": "2026-13-40"}},
                "verified.at must be a date YYYY-MM-DD",
            ),
            "verified.jobs_sha256": (
                {"verified": {**verified, "jobs_sha256": "abc"}},
                "verified.jobs_sha256 must be the 64-hex",
            ),
            "verified.missing": (
                {"verified": {"run": verified["run"], "at": verified["at"]}},
                "verified.jobs_sha256 is missing",
            ),
            "jinja": ({"maintainer": "{{ owner }}"}, "maintainer holds a Jinja"),
        }
        for label, (overrides, fragment) in cases.items():
            with self.subTest(case=label):
                self.assert_refused(
                    {OFFICIAL: official(**overrides)}, f"{OFFICIAL}: ", fragment
                )

    def test_name_of_an_in_tree_role_is_refused_naming_the_fix(self):
        (self.roles / OFFICIAL).mkdir()
        _registry, errors = self.read_registry({OFFICIAL: official()})
        self.assertIn(
            f"{OFFICIAL}: the in-tree role roles/{OFFICIAL} holds this name",
            "\n".join(errors),
        )

    def test_placed_copy_of_the_role_is_no_in_tree_role(self):
        write(
            self.roles / OFFICIAL / MARKER_FILE,
            marker_text(OFFICIAL, OFFICIAL, "x", "", ""),
        )
        _registry, errors = self.read_registry({OFFICIAL: official()})
        self.assertEqual([], errors)

    def test_two_entries_sharing_an_entity_name_are_refused(self):
        _registry, errors = self.read_registry({OFFICIAL: official(), ROLE: entry()})
        self.assertIn("entity name 'demo' is already held", "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
