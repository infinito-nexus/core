from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path

from cli.meta.ci.custom_roles.declaration import (
    WITHHELD,
    DeclarationError,
    masks_of,
    prepare,
    redact,
)
from utils.cache.yaml import dump_yaml_str, load_yaml, load_yaml_str

URL = "https://github.com/acme-private/landing-role.git"
TAG = "v7.3.1-hidden"
OWN_OWNER = "infinito-nexus"


def declaration(**sources: dict) -> str:
    return dump_yaml_str(
        {
            "applications": {
                group: {"custom": True, "source": source}
                for group, source in sources.items()
            }
        }
    )


class TestPrepare(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.roles = self.base / "roles"
        self.roles.mkdir()

    def test_writes_a_private_inventory_and_names_the_token_scope(self):
        text = declaration(
            **{
                "web-app-cst-landing": {
                    "url": URL,
                    "version": TAG,
                    "path": "roles/web-app-cst-landing",
                },
                "web-app-cst-store": {
                    "url": "https://github.com/acme-private/store",  # nocheck: url - fixture repository, never fetched
                    "version": "a" * 40,
                    "path": "web-app-cst-store",
                },
            }
        )
        prepared = prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertEqual(("web-app-cst-landing", "web-app-cst-store"), prepared.roles)
        self.assertEqual("acme-private", prepared.owner)
        self.assertEqual(("landing-role", "store"), prepared.repositories)
        self.assertTrue(prepared.inventory.is_file())
        written = self.base / "inv" / "group_vars" / "all.yml"
        self.assertEqual(load_yaml_str(text), load_yaml(written))
        self.assertEqual(0o600, stat.S_IMODE(written.stat().st_mode))
        self.assertEqual(0o700, stat.S_IMODE((self.base / "inv").stat().st_mode))

    def test_source_outside_github_https_is_refused_without_its_url(self):
        for url in ("git@gitlab.example:acme/role.git", "/srv/roles/landing"):
            text = declaration(
                **{
                    "web-app-cst-landing": {
                        "url": url,
                        "version": TAG,
                        "path": "x/web-app-cst-landing",
                    }
                }
            )
            with self.subTest(url=url), self.assertRaises(DeclarationError) as caught:
                prepare(text, self.base / "inv", self.roles, OWN_OWNER)
            self.assertIn("web-app-cst-landing", str(caught.exception))
            self.assertNotIn(url, str(caught.exception))

    def test_credentials_in_the_url_are_refused_without_the_url(self):
        url = "https://x-access-token:ghs_leakme@github.com/acme-private/landing-role"  # nocheck: url - fixture repository with a fake token, never fetched
        text = declaration(
            **{
                "web-app-cst-landing": {
                    "url": url,
                    "version": TAG,
                    "path": "web-app-cst-landing",
                }
            }
        )
        with self.assertRaises(DeclarationError) as caught:
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertNotIn("ghs_leakme", str(caught.exception))
        self.assertNotIn("acme-private", str(caught.exception))

    def test_two_owners_are_refused(self):
        text = declaration(
            **{
                "web-app-cst-a": {
                    "url": "https://github.com/one/a",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-a",
                },
                "web-app-cst-b": {
                    "url": "https://github.com/two/b",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-b",
                },
            }
        )
        with self.assertRaises(DeclarationError):
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)

    def test_a_mis_keyed_group_is_refused_without_its_key(self):
        for key in (URL, "acme-private/landing-role"):
            text = dump_yaml_str(
                {"applications": {key: {"custom": True, "source": {"url": URL}}}}
            )
            with self.subTest(key=key), self.assertRaises(DeclarationError) as caught:
                prepare(text, self.base / "inv", self.roles, OWN_OWNER)
            self.assertNotIn("acme-private", str(caught.exception))
            self.assertNotIn("landing-role", str(caught.exception))

    def test_anything_but_custom_declarations_is_refused(self):
        for text in (
            "",
            "applications: [",
            dump_yaml_str({"applications": {}, "hosts": {}}),
            dump_yaml_str({"applications": {"web-app-keycloak": {"custom": True}}}),
            dump_yaml_str({"applications": {"web-app-cst-a": {"source": {}}}}),
        ):
            with self.subTest(text=text), self.assertRaises(DeclarationError):
                prepare(text, self.base / "inv", self.roles, OWN_OWNER)


class TestRedact(unittest.TestCase):
    def test_masks_urls_versions_and_commits_but_keeps_role_names(self):
        data = load_yaml_str(
            declaration(
                **{
                    "web-app-cst-landing": {
                        "url": URL,
                        "version": TAG,
                        "path": "web-app-cst-landing",
                    }
                }
            )
        )
        masks = masks_of(data, own_owner="infinito-nexus")
        message = (
            f"web-app-cst-landing: git fetch of {TAG} failed: fatal: repository "
            f"'https://github.com/acme-private/landing-role/' not found at {'b' * 40} "  # nocheck: url - a git error message quoting the fixture repository
            "via git@github.com:acme-private/landing-role.git"
        )
        shown = redact(message, masks)
        for hidden in (URL, TAG, "acme-private", "landing-role", "b" * 40):
            self.assertNotIn(hidden, shown)
        self.assertIn("web-app-cst-landing", shown)
        self.assertIn(WITHHELD, shown)
        self.assertNotIn("web-app-cst-landing", masks)

    def test_the_run_repository_owner_stays_visible(self):
        data = load_yaml_str(
            declaration(
                **{
                    "web-app-cst-a": {
                        "url": "https://github.com/infinito-nexus/hidden-a",  # nocheck: url - fixture repository, never fetched
                        "version": TAG,
                        "path": "web-app-cst-a",
                    }
                }
            )
        )
        masks = masks_of(data, own_owner="infinito-nexus")
        self.assertNotIn("infinito-nexus", masks)
        self.assertIn("hidden-a", masks)

    def test_a_prefixed_repository_is_masked_unless_it_is_a_declared_role(self):
        data = load_yaml_str(
            declaration(
                **{
                    "web-app-cst-landing": {
                        "url": "https://github.com/acme-private/web-app-cst-internal-x",  # nocheck: url - fixture repository, never fetched
                        "version": TAG,
                        "path": "web-app-cst-landing",
                    },
                    "web-app-cst-store": {
                        "url": "https://github.com/acme-private/web-app-cst-store",  # nocheck: url - fixture repository, never fetched
                        "version": TAG,
                        "path": "web-app-cst-store",
                    },
                }
            )
        )
        masks = masks_of(data, own_owner="infinito-nexus")
        self.assertIn("web-app-cst-internal-x", masks)
        self.assertNotIn("web-app-cst-store", masks)
        self.assertNotIn("web-app-cst-landing", masks)


if __name__ == "__main__":
    unittest.main()
