# covers: cli/administration/deploy/lab/command.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.administration.deploy.lab.command import (
    Lab,
    inventory_vars,
    read_lab,
    source_of,
    write_declaration,
)
from cli.administration.roles.declaration import Source, read_declarations
from utils.cache import PROJECT_ROOT, ROLES_DIR
from utils.cache.yaml import dump_yaml, load_yaml
from utils.roles.custom import MANIFEST_FILE
from utils.roles.mapping import ROLE_FILE_META_MAIN

NAME = "web-app-cst-lab"


class TestLab(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.role = self.root / "checkout" / "roles" / NAME
        (self.role / "meta").mkdir(parents=True)
        (self.role / ROLE_FILE_META_MAIN).touch()

    def test_role_outside_a_checkout_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            source_of(self.role)

    def test_directory_that_is_no_role_is_refused(self) -> None:
        (self.root / "checkout" / ".git").mkdir()
        with self.assertRaises(SystemExit):
            source_of(self.role.parent)

    def test_address_with_a_login_is_refused_without_the_login(self) -> None:
        lab = self.root / "lab.yml"
        secret = "blueberry"
        for path in ("", f"/org/{NAME}"):
            with self.subTest(path=path):
                address = f"https://alice:{secret}@example.test{path}"
                dump_yaml(lab, {"custom": [address]})
                with self.assertRaises(SystemExit) as refused:
                    source_of(Path(read_lab(lab).custom[0]))
                self.assertNotIn(secret, str(refused.exception))

    def test_unknown_field_is_refused(self) -> None:
        lab = self.root / "lab.yml"
        dump_yaml(lab, {"custom": [str(self.role)], "services": []})
        with self.assertRaises(SystemExit):
            read_lab(lab)

    def test_broken_lab_file_is_refused_with_its_name(self) -> None:
        lab = self.root / "lab.yml"
        for text in (
            "custom: [",
            "- custom",
            "custom:\n",
            "custom: []\n---\ncustom: []\n",
        ):
            with self.subTest(text=text):
                lab.write_text(text)
                with self.assertRaisesRegex(SystemExit, str(lab)):
                    read_lab(lab)

    def test_broken_yaml_is_named_by_its_line_and_never_by_its_value(self) -> None:
        lab = self.root / "lab.yml"
        for value, place in (
            ("!blueberry", "line 3"),
            ("blue\x07berry", "one character"),
        ):
            with self.subTest(value=value):
                lab.write_text(f"custom: []\nvars:\n  password: {value}\n")
                with self.assertRaisesRegex(SystemExit, place) as refused:
                    read_lab(lab)
                self.assertNotIn("berry", str(refused.exception))

    def test_value_the_deploy_cannot_take_is_refused(self) -> None:
        lab = self.root / "lab.yml"
        for field in (
            {"variant": True},
            {"disable": ["$(shell id)"]},
            {"apps": ["web-app-a,$(shell id)"]},
            {"custom": ["/checkout/roles/$(shell id)"]},
            {"variant": "$(shell id)"},
            {"disable": "matomo"},
        ):
            with self.subTest(field=field):
                dump_yaml(lab, {"custom": [str(self.role)], **field})
                with self.assertRaisesRegex(SystemExit, str(lab)):
                    read_lab(lab)

    def test_empty_field_counts_as_left_out(self) -> None:
        lab = self.root / "lab.yml"
        lab.write_text(f"custom: [{self.role}]\nvars:\napps:\n")
        self.assertEqual(read_lab(lab), Lab(custom=[str(self.role)]))

    def test_written_declaration_is_what_the_pull_reads(self) -> None:
        source = {"url": str(self.root / "checkout"), "path": f"roles/{NAME}"}
        directory = self.root / "inventory"
        directory.mkdir()

        declared, errors = read_declarations(
            write_declaration(directory, [NAME], {NAME: source}), ROLES_DIR, (), {}, {}
        )

        self.assertEqual(errors, [])
        self.assertEqual(declared[NAME].url, source["url"])
        self.assertEqual(self.root / "checkout" / declared[NAME].path, self.role)

    def test_source_joins_the_variables_of_the_lab(self) -> None:
        sources = {NAME: {"url": "/checkout", "path": f"roles/{NAME}"}}
        lab = Lab(
            custom=[str(self.role)],
            vars={"flag": True, "applications": {NAME: {"services": {"a": 1}}}},
        )

        merged = inventory_vars(lab, sources)

        self.assertTrue(merged["flag"])
        self.assertEqual(
            merged["applications"][NAME],
            {"services": {"a": 1}, "custom": True, "source": sources[NAME]},
        )
        self.assertNotIn("source", lab.vars["applications"][NAME])

    def test_empty_applications_of_a_lab_still_get_the_source(self) -> None:
        sources = {NAME: {"url": "/checkout", "path": f"roles/{NAME}"}}
        for applications in (None, {NAME: None}):
            with self.subTest(applications=applications):
                lab = Lab(custom=[], vars={"applications": applications})
                merged = inventory_vars(lab, sources)["applications"]
                self.assertEqual(merged[NAME]["source"], sources[NAME])

    def test_roles_the_registry_only_lists_are_pulled_as_fork_and_as_app(self) -> None:
        official = next(iter(load_yaml(PROJECT_ROOT / MANIFEST_FILE)))
        listed = {
            name: Source("https://example.test/role.git", "v1.0.0", f"roles/{name}")
            for name in (official, "web-app-listed")
        }
        source = {
            "url": "/checkout",
            "path": f"roles/{official}",
            "version": "a" * 40,
        }
        directory = self.root / "inventory"
        directory.mkdir()

        declared, errors = read_declarations(
            write_declaration(directory, list(listed), {official: source}),
            ROLES_DIR,
            (),
            listed,
            listed,
        )

        self.assertEqual(errors, [])
        self.assertEqual(declared[official].url, source["url"])
        self.assertEqual(declared[official].version, source["version"])
        self.assertEqual(declared[official].replaces, listed[official])
        self.assertEqual(declared["web-app-listed"], listed["web-app-listed"])


if __name__ == "__main__":
    unittest.main()
