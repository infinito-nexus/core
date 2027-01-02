# covers: .github/workflows/call-role-verify.yml group_vars/all/08_networks.yml roles/** templates/roles/licenses/** templates/roles/repository/** templates/roles/skeleton/** templates/roles/types/common/** templates/roles/types/system-service/** templates/roles/types/tooling/** templates/roles/types/user/**
from __future__ import annotations

import datetime as dt
import hashlib
import unittest
from pathlib import Path

from cli.contributing.role.repository import render as repository
from cli.contributing.role.repository.manifest import TYPES
from cli.contributing.role.skeleton.render import RenderError
from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.applications.wazuh.monitoring import contract_errors, read_role
from utils.roles.mapping import (
    ROLE_FILE_META_LICENSE,
    ROLE_FILE_META_MAIN,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_USERS,
)
from utils.roles.required_by_coverage import role_has_required_by, role_is_invokable
from utils.roles.type import get_role_types
from utils.roles.validation.mapping import role_violations

from ._fixtures import (
    APPLICATION,
    BASES,
    COMMIT,
    DEV_APPLICATION,
    OTHER_COMMIT,
    SYSTEM_SERVICE,
    TOOLING,
    USER,
    RepositoryCase,
    manifest,
)

WORKFLOWS = Path(".github", "workflows")
CALLER = WORKFLOWS / "verify.yml"
UPDATE = WORKFLOWS / "update.yml"
RELEASE = WORKFLOWS / "release.yml"
ROOT_FILES = {
    ".gitignore",
    "CHANGELOG.md",
    "LICENSE",
    "README.md",
    "infinito.yml",
    CALLER.as_posix(),
    UPDATE.as_posix(),
    RELEASE.as_posix(),
    *(f".github/scripts/{name}.sh" for name in ("pin", "release", "update")),
}


def _tree(root: Path) -> set[str]:
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")  # nocheck: project-walk tempdir render
        if path.is_file()
    }


def _yaml(path: Path):
    return load_yaml_str(read_text(str(path)))


def _triggers(workflow: dict) -> dict:
    return workflow[True]


def _sha256(path: Path) -> str:
    return hashlib.sha256(read_text(str(path)).encode("utf-8")).hexdigest()


class TestTree(RepositoryCase, unittest.TestCase):
    def test_every_type_renders_the_root_files_and_one_role(self):
        for role_type in TYPES:
            with self.subTest(role_type=role_type):
                self.setUp()
                parsed = manifest(BASES[role_type])
                root = self.render(parsed)
                files = _tree(root)
                self.assertEqual(
                    (ROOT_FILES, {parsed.role}),
                    (
                        {path for path in files if not path.startswith("roles/")},
                        {
                            path.split("/")[1]
                            for path in files
                            if path.startswith("roles/")
                        },
                    ),
                )

    def test_every_role_passes_the_mapping_schema_of_its_type(self):
        for role_type in TYPES:
            with self.subTest(role_type=role_type):
                self.setUp()
                parsed = manifest(BASES[role_type])
                role_dir = self.render(parsed) / "roles" / parsed.role
                self.assertEqual(
                    ([], frozenset({role_type})),
                    (role_violations(role_dir), get_role_types(role_dir)),
                )

    def test_every_rendered_yaml_file_parses(self):
        for role_type in TYPES:
            with self.subTest(role_type=role_type):
                self.setUp()
                root = self.render(manifest(BASES[role_type]))
                paths = sorted(path for path in _tree(root) if path.endswith(".yml"))
                for path in paths:
                    with self.subTest(path=path):
                        _yaml(root / path)

    def test_infinito_yml_carries_the_manifest_core(self):
        root = self.render(manifest(SYSTEM_SERVICE))
        self.assertEqual(SYSTEM_SERVICE["core"], _yaml(root / "infinito.yml")["core"])


class TestCoreLints(RepositoryCase, unittest.TestCase):
    def test_every_role_passes_the_required_by_lint_of_core(self):
        for base in (*BASES.values(), DEV_APPLICATION):
            with self.subTest(role=base["role"]):
                self.setUp()
                parsed = manifest(base)
                roles = self.render(parsed) / "roles"
                self.assertTrue(
                    role_is_invokable(parsed.role)
                    or role_has_required_by(parsed.role, roles)
                )

    def test_a_watched_role_declares_a_contract_that_never_expires(self):
        cases = (
            (APPLICATION, "web-app-notesexample", "stdout"),
            (SYSTEM_SERVICE, "svc-bkp-notesexample", "unit:svc-bkp-notesexample"),
            (TOOLING, "svc-opt-notesexample", "none"),
        )
        for base, name, log in cases:
            with self.subTest(role=name):
                self.setUp()
                invokable = {key: base[key] for key in base if key != "required_by"}
                root = self.render(manifest(invokable, role=name)) / "roles"
                role = read_role(root / name)
                self.assertEqual([], contract_errors(role, dt.date.max))
                self.assertEqual(log, role.contract.log)

    def test_a_role_outside_the_contract_declares_none(self):
        for base in (SYSTEM_SERVICE, USER, TOOLING):
            with self.subTest(role=base["role"]):
                self.setUp()
                root = self.render(manifest(base)) / "roles"
                self.assertTrue(read_role(root / base["role"]).open)

    def test_a_reserved_yaml_word_stays_a_string_key(self):
        cases = (
            (USER, "user-null", (ROLE_FILE_META_SERVICES, ROLE_FILE_META_USERS)),
            (APPLICATION, "web-app-yes", (ROLE_FILE_META_SERVICES,)),
        )
        for base, role, files in cases:
            for relative in files:
                with self.subTest(role=role, file=relative):
                    self.setUp()
                    role_dir = self.render(manifest(base, role=role)) / "roles" / role
                    self.assertIn(role.rsplit("-", 1)[1], _yaml(role_dir / relative))

    def test_galaxy_names_the_role_code_licence_not_the_software_one(self):
        parsed = manifest(APPLICATION)
        role_dir = self.render(parsed) / "roles" / parsed.role
        galaxy = _yaml(role_dir / ROLE_FILE_META_MAIN)["galaxy_info"]
        self.assertEqual(
            (parsed.license, parsed.maintainer, parsed.application.license, None),
            (
                galaxy["license"],
                galaxy["author"],
                _yaml(role_dir / ROLE_FILE_META_LICENSE)["spdx"],
                galaxy.get("company"),
            ),
        )


class TestWorkflows(RepositoryCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.root = self.render(self.parsed)

    def test_the_caller_is_one_job_using_core_at_the_pinned_commit(self):
        workflow = _yaml(self.root / CALLER)
        (job,) = workflow["jobs"].values()
        workflow_path, ref = job["uses"].split("@")
        self.assertEqual(
            (COMMIT, {"role": self.parsed.role}, None),
            (ref, job["with"], job.get("steps")),
        )
        self.assertTrue(workflow_path.startswith(repository.CORE_SLUG + "/"))

    def test_the_caller_grants_every_permission_core_s_verify_requests(self):
        granted = _yaml(self.root / CALLER)["permissions"]
        called = PROJECT_ROOT / WORKFLOWS / repository.VERIFY_WORKFLOW
        requested = _yaml(called)["permissions"]
        self.assertEqual(
            {},
            {
                scope: level
                for scope, level in requested.items()
                if granted.get(scope) not in (level, "write")
            },
        )

    def test_the_caller_runs_on_core_release_dispatch(self):
        triggers = _triggers(_yaml(self.root / CALLER))
        self.assertEqual(
            _triggers(_yaml(self.root / UPDATE))["repository_dispatch"],
            triggers["repository_dispatch"],
        )


class TestCallerSha256(RepositoryCase, unittest.TestCase):
    def test_the_digest_is_the_one_of_the_rendered_caller(self):
        parsed = manifest(APPLICATION)
        root = self.render(parsed)
        self.assertEqual(
            _sha256(root / CALLER),
            repository.caller_sha256(
                parsed.core.version, parsed.core.commit, parsed.role
            ),
        )

    def test_every_template_input_changes_the_digest(self):
        base = ("v17.0.0", COMMIT, "web-app-notesexample")
        variants = (
            ("v17.0.1", COMMIT, "web-app-notesexample"),
            ("v17.0.0", OTHER_COMMIT, "web-app-notesexample"),
            ("v17.0.0", COMMIT, "web-app-notesother"),
        )
        for variant in variants:
            with self.subTest(variant=variant):
                self.assertNotEqual(
                    repository.caller_sha256(*base), repository.caller_sha256(*variant)
                )

    def test_the_rendered_caller_pins_the_commit_the_digest_was_computed_for(self):
        parsed = manifest(
            SYSTEM_SERVICE, core={**SYSTEM_SERVICE["core"], "commit": OTHER_COMMIT}
        )
        root = self.render(parsed)
        (job,) = _yaml(root / CALLER)["jobs"].values()
        self.assertEqual(
            (
                OTHER_COMMIT,
                repository.caller_sha256(
                    parsed.core.version, OTHER_COMMIT, parsed.role
                ),
            ),
            (job["uses"].split("@")[1], _sha256(root / CALLER)),
        )


class TestTarget(RepositoryCase, unittest.TestCase):
    def test_a_non_empty_target_is_refused_without_force_and_left_untouched(self):
        self.target.mkdir()
        (self.target / "keep").write_text("x", encoding="utf-8")
        with self.assertRaises(RenderError):
            self.render(manifest(SYSTEM_SERVICE))
        self.assertEqual({"keep"}, _tree(self.target))

    def test_force_renders_into_a_non_empty_target_and_keeps_foreign_files(self):
        self.target.mkdir()
        (self.target / "keep").write_text("x", encoding="utf-8")
        root = self.render(manifest(SYSTEM_SERVICE), force=True)
        self.assertEqual(
            (True, True), ((root / "keep").is_file(), (root / "LICENSE").is_file())
        )

    def test_an_in_tree_role_of_the_same_name_is_refused(self):
        parsed = manifest(APPLICATION)
        self.in_tree = (Path("/core/roles") / parsed.role,)
        with self.assertRaises(RenderError) as raised:
            self.render(parsed)
        self.assertIn(parsed.role, raised.exception.errors[0])
        self.assertFalse(self.target.exists())

    def test_a_registry_role_of_the_same_entity_is_refused_for_every_type(self):
        self.listed = frozenset({"web-app-cst-cosmos"})
        for base in BASES.values():
            role = base["role"].replace("notesexample", "cosmos")
            role = role.replace("notesreader", "cosmos")
            with self.subTest(role=role):
                self.setUp()
                with self.assertRaises(RenderError):
                    self.render(manifest(base, role=role))
                self.assertFalse(self.target.exists())

    def test_a_registry_role_of_the_same_name_is_refused(self):
        parsed = manifest(SYSTEM_SERVICE)
        self.listed = frozenset({parsed.role})
        with self.assertRaises(RenderError):
            self.render(parsed)

    def test_a_system_service_sharing_an_in_tree_entity_is_refused(self):
        self.in_tree = (Path("/core/roles/web-app-notesexample"),)
        with self.assertRaises(RenderError) as raised:
            self.render(manifest(SYSTEM_SERVICE))
        self.assertIn("web-app-notesexample", raised.exception.errors[0])

    def test_a_user_declared_by_an_in_tree_role_is_refused(self):
        owner = self.target.parent / "roles" / "user-elsewhere"
        users = owner / ROLE_FILE_META_USERS
        users.parent.mkdir(parents=True)
        users.write_text("notesreader: {}\n", encoding="utf-8")
        self.in_tree = (owner,)
        with self.assertRaises(RenderError) as raised:
            self.render(manifest(USER))
        self.assertIn("user-elsewhere", raised.exception.errors[0])

    def test_an_application_sharing_an_in_tree_entity_is_refused_by_the_skeleton(self):
        self.in_tree = (Path("/core/roles/sys-ctl-cln-notesexample"),)
        with self.assertRaises(RenderError):
            self.render(manifest(APPLICATION))
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
