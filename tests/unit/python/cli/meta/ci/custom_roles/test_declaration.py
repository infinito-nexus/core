# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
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

    def test_a_private_role_with_a_normal_name_is_prepared(self):
        text = declaration(
            **{
                "web-app-landing": {
                    "url": URL,
                    "version": TAG,
                    "path": "web-app-landing",
                }
            }
        )
        prepared = prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertEqual(("web-app-landing",), prepared.roles)

    def test_a_fork_of_an_official_role_is_refused_without_naming_its_address(self):
        fork = {"url": URL, "version": TAG}
        for block in ({"fork": fork}, {"custom": True, "fork": fork}):
            with self.subTest(keys=sorted(block)):
                text = dump_yaml_str({"applications": {"web-app-landing": block}})
                with self.assertRaises(DeclarationError) as caught:
                    prepare(text, self.base / "inv", self.roles, OWN_OWNER)
                self.assertEqual(
                    "web-app-landing: CUSTOM_ROLES_DECLARATION declares private "
                    "roles only; CI runs an official role from its pin, never from "
                    "a fork",
                    str(caught.exception),
                )

    def test_a_private_role_named_like_an_official_role_is_refused(self):
        official = {
            "url": "https://github.com/acme/i8-role-landing.git",
            "version": "v1.0.0",
            "commit": "1" * 40,
            "path": "roles/web-app-landing",
            "description": "Landing page.",
            "infinito": {"version": "v17.0.0", "commit": "2" * 40},
            "license": "MIT",
            "maintainer": "acme",
            "status": "verified",
            "verified": {
                "run": "https://github.example/acme/i8-role-landing/actions/runs/1",
                "at": "2026-12-16",
                "jobs_sha256": "3" * 64,
            },
            "bundled": False,
        }
        (self.base / "meta").mkdir()
        (self.base / "meta" / "official_roles.yml").write_text(
            dump_yaml_str({"web-app-landing": official}), encoding="utf-8"
        )
        text = declaration(
            **{
                "web-app-landing": {
                    "url": URL,
                    "version": TAG,
                    "path": "web-app-landing",
                }
            }
        )
        with self.assertRaises(DeclarationError) as caught:
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertIn("declare the plain name web-app-landing", str(caught.exception))

    def test_a_group_without_a_role_category_is_refused_without_its_name(self):
        text = declaration(landing={"url": URL, "version": TAG, "path": "x"})
        with self.assertRaises(DeclarationError) as caught:
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertIn("group 1 of applications", str(caught.exception))
        self.assertIn("rename it to <category>-<entity>", str(caught.exception))
        self.assertNotIn("landing", str(caught.exception))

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

    def test_a_renamed_role_directory_is_refused_without_its_name(self):
        text = declaration(
            **{
                "web-app-cst-landing": {
                    "url": URL,
                    "version": TAG,
                    "path": "roles/confidential-layout",
                }
            }
        )
        with self.assertRaises(DeclarationError) as caught:
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertIn("web-app-cst-landing", str(caught.exception))
        self.assertIn("source.path", str(caught.exception))
        self.assertNotIn("confidential", str(caught.exception))

    def test_two_owners_are_refused(self):
        text = declaration(
            **{
                "web-app-cst-a": {
                    "url": "https://github.com/first-owner/alpha-role",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-a",
                },
                "web-app-cst-b": {
                    "url": "https://github.com/second-owner/beta-role",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-b",
                },
                "web-app-cst-c": {
                    "url": "https://github.com/First-Owner/alpha-role",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-c",
                },
            }
        )
        with self.assertRaises(DeclarationError) as caught:
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        message = str(caught.exception)
        self.assertIn("spans more than one GitHub owner", message)
        self.assertIn("web-app-cst-a, web-app-cst-c / web-app-cst-b", message)
        for hidden in ("second-owner", "beta-role", TAG):
            self.assertNotIn(hidden, message)

    def test_one_owner_spelled_in_two_cases_is_one_owner(self):
        text = declaration(
            **{
                "web-app-cst-a": {
                    "url": "https://github.com/Acme-Private/alpha-role",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-a",
                },
                "web-app-cst-b": {
                    "url": "https://github.com/acme-private/beta-role",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-b",
                },
            }
        )
        prepared = prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertEqual("acme-private", prepared.owner.lower())
        self.assertEqual(("alpha-role", "beta-role"), prepared.repositories)
        self.assertLessEqual({"Acme-Private", "acme-private"}, set(prepared.masks))

    def test_existing_paths_are_narrowed_to_owner_only_modes(self):
        inventory = self.base / "inv"
        group_vars = inventory / "group_vars"
        group_vars.mkdir(parents=True)
        written = group_vars / "all.yml"
        written.write_text("stale\n", encoding="utf-8")
        for path, mode in ((inventory, 0o755), (group_vars, 0o755), (written, 0o644)):
            path.chmod(mode)
        text = declaration(
            **{
                "web-app-cst-landing": {
                    "url": URL,
                    "version": TAG,
                    "path": "web-app-cst-landing",
                }
            }
        )
        with written.open(encoding="utf-8") as stale_reader:
            prepare(text, inventory, self.roles, OWN_OWNER)
            self.assertEqual("stale\n", stale_reader.read())
        for path, mode in ((inventory, 0o700), (group_vars, 0o700), (written, 0o600)):
            with self.subTest(path=path.name):
                self.assertEqual(mode, stat.S_IMODE(path.stat().st_mode))

    def test_a_symlinked_directory_is_refused_and_left_untouched(self):
        target = self.base / "elsewhere"
        target.mkdir(mode=0o755)
        text = declaration(
            **{
                "web-app-cst-landing": {
                    "url": URL,
                    "version": TAG,
                    "path": "web-app-cst-landing",
                }
            }
        )
        for planted in ("inv", "inv/group_vars"):
            link = self.base / planted
            link.parent.mkdir(exist_ok=True)
            link.symlink_to(target, target_is_directory=True)
            with self.subTest(planted=planted), self.assertRaises(DeclarationError):
                prepare(text, self.base / "inv", self.roles, OWN_OWNER)
            self.assertEqual([], sorted(target.iterdir()))
            self.assertEqual(0o755, stat.S_IMODE(target.stat().st_mode))
            link.unlink()

    def test_a_source_line_the_runner_trims_into_a_recurring_mask_is_refused(self):
        for field, text in (
            (
                "version",
                declaration(
                    **{
                        "web-app-cst-a": {
                            "url": URL,
                            "version": " 7",
                            "path": "web-app-cst-a",
                        }
                    }
                ),
            ),
            (
                "path",
                (
                    "applications:\n"
                    "  web-app-cst-a:\n"
                    "    custom: true\n"
                    "    source:\n"
                    f"      url: '{URL}'\n"
                    f"      version: {TAG}\n"
                    '      path: "x\\n  00\\n/web-app-cst-a"\n'
                ),
            ),
        ):
            with (
                self.subTest(field=field),
                self.assertRaises(DeclarationError) as caught,
            ):
                prepare(text, self.base / "inv", self.roles, OWN_OWNER)
            self.assertIn(f"web-app-cst-a: source.{field}", str(caught.exception))

    def test_a_secret_line_that_recurs_in_the_escaped_matrix_is_refused(self):
        text = (
            "{applications: {web-app-cst-landing: {custom: true, source: {url: '"
            + URL
            + "', version: "
            + TAG
            + ", path: web-app-cst-landing}}}\n}\n"
        )
        with self.assertRaises(DeclarationError) as caught:
            prepare(text, self.base / "inv", self.roles, OWN_OWNER)
        self.assertIn("line 2 of", str(caught.exception))
        for hidden in (URL, TAG):
            self.assertNotIn(hidden, str(caught.exception))

    def test_a_source_value_that_recurs_in_the_escaped_matrix_is_refused(self):
        for field, source in (
            ("version", {"url": URL, "version": "42", "path": "web-app-cst-a"}),
            (
                "url",
                {
                    "url": "https://github.com/acme-private/cafe",  # nocheck: url - fixture repository, never fetched
                    "version": TAG,
                    "path": "web-app-cst-a",
                },
            ),
        ):
            text = declaration(**{"web-app-cst-a": source})
            with (
                self.subTest(field=field),
                self.assertRaises(DeclarationError) as caught,
            ):
                prepare(text, self.base / "inv", self.roles, OWN_OWNER)
            self.assertIn(f"web-app-cst-a: source.{field}", str(caught.exception))
            for hidden in (source["url"], source["version"]):
                self.assertNotIn(hidden, str(caught.exception))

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
