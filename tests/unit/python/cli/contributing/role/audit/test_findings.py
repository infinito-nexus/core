# covers: group_vars/all/08_networks.yml roles/** templates/roles/licenses/** templates/roles/repository/** templates/roles/skeleton/** templates/roles/types/common/** templates/roles/types/system-service/** templates/roles/types/tooling/** templates/roles/types/user/**
from __future__ import annotations

import shutil
import unittest
from typing import TYPE_CHECKING

from cli.contributing.role.audit.findings import (
    CALLER,
    LICENCE,
    MAPPING,
    NAME,
    PIN,
    PLACEMENT,
    PREFIXED,
    CoreTree,
    audit,
)
from cli.contributing.role.repository import render as repository
from cli.contributing.role.repository.manifest import TYPES
from cli.contributing.role.repository.pin import PIN_FILE
from cli.contributing.role.repository.render import (
    LICENSE_FILE,
    ROLES_DIR,
    repository_name,
)
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    APPLICATION,
    BASES,
    COMMIT,
    RepositoryCase,
    manifest,
)
from utils.cache.yaml import dump_yaml
from utils.roles.custom import MANIFEST_FILE, PREFIX
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from pathlib import Path


def _registry_entry(role: str, url: str) -> dict:
    return {
        "url": url,
        "version": "v1.0.0",
        "commit": COMMIT,
        "path": f"roles/{role}",
        "description": "Self-hosted note taking web application",
        "infinito": {"version": "v17.0.0", "commit": COMMIT},
        "license": "MIT",
        "maintainer": "infinito-nexus",
        "status": "verified",
        "verified": {
            "run": "https://github.example/infinito-nexus/x/actions/runs/1",
            "at": "2026-12-16",
            "jobs_sha256": "ab" * 32,
        },
        "bundled": False,
    }


class AuditCase(RepositoryCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.target = self.target.parent / repository_name(self.parsed.role)
        core = self.target.parent / "core"
        (core / ROLES_DIR).mkdir(parents=True)
        self.tree = CoreTree(core / ROLES_DIR, core / MANIFEST_FILE, core)

    def kinds(self, root: Path) -> list[str]:
        return [finding.kind for finding in audit(root, self.tree)]

    def rendered(self) -> Path:
        return self.render(self.parsed)

    def role_dir(self, root: Path) -> Path:
        return root / ROLES_DIR / self.parsed.role

    def product(self, *parts: str) -> Path:
        role = self.role_dir(self.rendered())
        moved = self.target.parent.joinpath("product", *parts)
        shutil.copytree(role, moved)
        return self.target.parent / "product"


class TestCleanRepository(AuditCase, unittest.TestCase):
    def test_a_rendered_repository_of_every_type_has_no_finding(self):
        for role_type in TYPES:
            with self.subTest(role_type=role_type):
                self.setUp()
                self.parsed = manifest(BASES[role_type])
                self.target = self.target.parent / repository_name(self.parsed.role)
                self.assertEqual([], self.kinds(self.rendered()))

    def test_a_product_repository_without_roles_has_no_finding(self):
        root = self.target.parent / "product"
        (root / ROLES_DIR / "notes").mkdir(parents=True)
        (root / "README.md").write_text("x", encoding="utf-8")
        self.assertEqual([], self.kinds(root))


class TestPlacement(AuditCase, unittest.TestCase):
    def test_a_role_next_to_product_code_is_misplaced(self):
        root = self.product("ansible", ROLES_DIR, self.parsed.role)
        self.assertEqual([PLACEMENT], self.kinds(root))

    def test_a_role_under_roles_of_a_product_repository_is_misplaced(self):
        root = self.product(ROLES_DIR, self.parsed.role)
        self.assertEqual([PLACEMENT], self.kinds(root))

    def test_a_role_off_roles_in_a_role_repository_is_misplaced(self):
        root = self.rendered()
        shutil.copytree(
            self.role_dir(root), root / "ansible" / ROLES_DIR / "web-app-notesmore"
        )
        self.assertEqual([PLACEMENT], self.kinds(root))

    def test_a_second_role_under_roles_is_misplaced(self):
        root = self.rendered()
        shutil.copytree(self.role_dir(root), root / ROLES_DIR / "web-app-notesmore")
        self.assertEqual([PLACEMENT], self.kinds(root))

    def test_a_role_repository_named_after_another_entity_is_misplaced(self):
        root = self.rendered()
        renamed = root.parent / "i8-role-somethingelse"
        root.rename(renamed)
        self.assertEqual([PLACEMENT], self.kinds(renamed))

    def test_a_role_repository_without_a_role_is_misplaced(self):
        root = self.rendered()
        shutil.rmtree(self.role_dir(root))
        self.assertEqual([PLACEMENT], self.kinds(root))


class TestPrefix(AuditCase, unittest.TestCase):
    def test_a_deprecated_prefix_is_reported_beside_its_placement(self):
        root = self.product("ansible", ROLES_DIR, f"{PREFIX}notesexample")
        self.assertEqual([PLACEMENT, PREFIXED], self.kinds(root))


class TestPin(AuditCase, unittest.TestCase):
    def test_a_missing_pin_is_reported(self):
        root = self.rendered()
        (root / PIN_FILE).unlink()
        self.assertEqual([PIN], self.kinds(root))

    def test_a_wrong_pin_is_reported(self):
        root = self.rendered()
        path = root / PIN_FILE
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read
        path.write_text(text.replace(COMMIT, "abc"), encoding="utf-8")
        self.assertEqual([PIN], self.kinds(root))


class TestCaller(AuditCase, unittest.TestCase):
    def test_caller_drift_is_reported(self):
        root = self.rendered()
        path = root / repository.CALLER
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read
        path.write_text(text + "\n", encoding="utf-8")
        self.assertEqual([CALLER], self.kinds(root))

    def test_a_pin_to_a_commit_core_lacks_is_a_pin_finding(self):
        root = self.rendered()
        self.templates.clear()
        self.assertEqual([PIN], self.kinds(root))


class TestLicence(AuditCase, unittest.TestCase):
    def test_a_missing_licence_is_reported(self):
        root = self.rendered()
        (root / LICENSE_FILE).unlink()
        self.assertEqual([LICENCE], self.kinds(root))

    def test_an_empty_licence_is_reported(self):
        root = self.rendered()
        (root / LICENSE_FILE).write_text("", encoding="utf-8")
        self.assertEqual([LICENCE], self.kinds(root))


class TestMapping(AuditCase, unittest.TestCase):
    def test_a_role_missing_a_mandatory_file_is_reported(self):
        root = self.rendered()
        (self.role_dir(root) / ROLE_FILE_META_SERVICES).unlink()
        self.assertEqual({MAPPING}, set(self.kinds(root)))


class TestNames(AuditCase, unittest.TestCase):
    def registry(self, url: str) -> None:
        self.tree.registry.parent.mkdir(parents=True, exist_ok=True)
        dump_yaml(
            self.tree.registry,
            {self.parsed.role: _registry_entry(self.parsed.role, url)},
        )

    def test_an_in_tree_role_of_the_same_name_collides(self):
        (self.tree.roles_dir / self.parsed.role).mkdir()
        self.assertEqual([NAME], self.kinds(self.rendered()))

    def test_an_in_tree_role_of_the_same_entity_collides(self):
        (self.tree.roles_dir / "sys-ctl-cln-notesexample").mkdir()
        self.assertEqual([NAME], self.kinds(self.rendered()))

    def test_a_registry_role_from_another_repository_collides(self):
        self.registry("https://github.com/someone/i8-role-notesfork.git")
        self.assertEqual([NAME], self.kinds(self.rendered()))

    def test_the_registry_entry_of_the_repository_itself_does_not_collide(self):
        root = self.rendered()
        self.registry(f"https://github.com/infinito-nexus/{root.name}.git")
        self.assertEqual([], self.kinds(root))

    def test_a_name_outside_every_category_is_reported(self):
        root = self.product("ansible", ROLES_DIR, "notacategory-notesexample")
        self.assertIn(NAME, self.kinds(root))


if __name__ == "__main__":
    unittest.main()
