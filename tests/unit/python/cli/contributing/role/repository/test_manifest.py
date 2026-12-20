# covers: roles/** templates/roles/licenses/**
from __future__ import annotations

import unittest

from cli.contributing.role.repository.manifest import (
    licenses,
    schema,
    validate,
)
from utils.roles.mapping import ROLE_TYPES

from ._fixtures import (
    APPLICATION,
    BASES,
    SYSTEM_SERVICE,
    TOOLING,
    USER,
    data,
    fields_of,
)


def _keys(manifest: dict) -> set[str]:
    out = set()
    for key, value in manifest.items():
        if isinstance(value, dict):
            out |= {f"{key}.{sub}" for sub in value}
        else:
            out.add(key)
    return out


class TestValid(unittest.TestCase):
    def test_every_manifest_key_is_a_schema_field(self):
        names = {item["name"] for item in schema()}
        for base in BASES.values():
            with self.subTest(role=base["role"]):
                self.assertEqual(set(), _keys(base) - names)

    def test_the_application_derives_its_skeleton_name_from_the_role(self):
        parsed, _errors = validate(data(APPLICATION))
        self.assertTrue(parsed.role.endswith(f"-{parsed.application.name}"))


class TestLicense(unittest.TestCase):
    def test_the_licence_is_mandatory(self):
        manifest = data(SYSTEM_SERVICE)
        del manifest["license"]
        parsed, errors = validate(manifest)
        self.assertEqual((None, ["license"]), (parsed, fields_of(errors)))

    def test_every_supported_licence_validates(self):
        for spdx in licenses():
            with self.subTest(spdx=spdx):
                self.assertEqual([], validate(data(SYSTEM_SERVICE, license=spdx))[1])

    def test_an_unsupported_spdx_id_fails_and_lists_the_supported_ones(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, license="GPL-2.0-only"))
        self.assertEqual(["license"], fields_of(errors))
        for spdx in licenses():
            with self.subTest(spdx=spdx):
                self.assertIn(spdx, errors[0])


class TestRole(unittest.TestCase):
    def test_the_deprecated_custom_prefix_is_refused(self):
        _parsed, errors = validate(data(APPLICATION, role="web-app-cst-notesexample"))
        self.assertEqual(["role"], fields_of(errors))

    def test_a_name_outside_every_category_is_refused(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, role="notes-example"))
        self.assertEqual(["role"], fields_of(errors))

    def test_a_bare_category_path_is_refused(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, role="web-app"))
        self.assertEqual(["role"], fields_of(errors))

    def test_a_trailing_dash_leaving_no_entity_is_refused(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, role="web-app-"))
        self.assertEqual(["role"], fields_of(errors))

    def test_a_trailing_newline_in_the_maintainer_is_refused(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, maintainer="infinito-nexus\n"))
        self.assertEqual(["maintainer"], fields_of(errors))

    def test_the_copyright_year_is_mandatory_and_bounded(self):
        manifest = data(SYSTEM_SERVICE)
        del manifest["year"]
        for case in (
            manifest,
            data(SYSTEM_SERVICE, year=True),
            data(SYSTEM_SERVICE, year="2026"),
        ):
            with self.subTest(year=case.get("year")):
                self.assertEqual(["year"], fields_of(validate(case)[1]))

    def test_a_name_breaking_the_naming_convention_is_refused(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, role="svc-db_notes_x"))
        self.assertEqual(["role"], fields_of(errors))

    def test_any_invokable_category_is_allowed(self):
        manifest = data(SYSTEM_SERVICE)
        del manifest["required_by"]
        for role in ("svc-db-notesexample", "dsk-notesexample", "web-opt-notes"):
            with self.subTest(role=role):
                self.assertEqual([], validate({**manifest, "role": role})[1])

    def test_any_non_invokable_category_is_allowed(self):
        for role in ("svc-ctl-hlth-notes", "sys-front-notes", "dev-notesexample"):
            with self.subTest(role=role):
                self.assertEqual([], validate(data(SYSTEM_SERVICE, role=role))[1])


class TestRequiredBy(unittest.TestCase):
    def test_a_non_invokable_role_needs_required_by(self):
        manifest = data(SYSTEM_SERVICE)
        del manifest["required_by"]
        self.assertEqual(["required_by"], fields_of(validate(manifest)[1]))

    def test_an_invokable_role_refuses_required_by(self):
        manifest = data(APPLICATION, required_by={"categories": ["web"]})
        self.assertEqual(["required_by"], fields_of(validate(manifest)[1]))

    def test_a_category_the_run_log_verifier_cannot_match_is_refused(self):
        manifest = data(SYSTEM_SERVICE, required_by={"categories": ["svc-ctl-hlth"]})
        self.assertEqual(["required_by.categories"], fields_of(validate(manifest)[1]))

    def test_empty_lists_name_nothing(self):
        manifest = data(SYSTEM_SERVICE, required_by={"categories": [], "roles": []})
        self.assertEqual(["required_by"], fields_of(validate(manifest)[1]))

    def test_unknown_names_are_refused(self):
        manifest = data(
            SYSTEM_SERVICE,
            required_by={"categories": ["web-nope"], "roles": ["web-app-notesmissing"]},
        )
        self.assertEqual(
            ["required_by.categories", "required_by.roles"],
            fields_of(validate(manifest)[1]),
        )


class TestType(unittest.TestCase):
    def test_every_role_type_of_the_mapping_validates(self):
        self.assertEqual(set(ROLE_TYPES), set(BASES))
        for role_type, base in BASES.items():
            with self.subTest(role_type=role_type):
                self.assertEqual([], validate(data(base))[1])

    def test_an_unknown_type_fails(self):
        _parsed, errors = validate(data(SYSTEM_SERVICE, type="library"))
        self.assertEqual(["type"], fields_of(errors))

    def test_a_user_role_needs_the_user_category(self):
        _parsed, errors = validate(data(USER, role="dev-notesreader"))
        self.assertEqual(["type"], fields_of(errors))

    def test_a_tooling_role_refuses_the_user_category(self):
        _parsed, errors = validate(data(TOOLING, role="user-notesexample"))
        self.assertEqual(["type"], fields_of(errors))

    def test_an_application_needs_its_skeleton_fields(self):
        manifest = data(APPLICATION)
        del manifest["application"]
        self.assertEqual(["application"], fields_of(validate(manifest)[1]))

    def test_skeleton_errors_are_scoped_under_application(self):
        manifest = data(APPLICATION)
        manifest["application"]["port"] = 0
        self.assertEqual(["application.port"], fields_of(validate(manifest)[1]))

    def test_a_system_service_refuses_application_fields(self):
        manifest = data(SYSTEM_SERVICE, application=APPLICATION["application"])
        self.assertEqual(["application"], fields_of(validate(manifest)[1]))


class TestCore(unittest.TestCase):
    def test_the_version_must_be_a_release_tag_and_the_commit_full_hex(self):
        core = {**SYSTEM_SERVICE["core"], "version": "17.0", "commit": "abc"}
        self.assertEqual(
            ["core.version", "core.commit"],
            fields_of(validate(data(SYSTEM_SERVICE, core=core))[1]),
        )

    def test_a_trailing_newline_never_passes_a_pinned_value(self):
        for key in ("version", "commit"):
            with self.subTest(key=key):
                core = {**SYSTEM_SERVICE["core"]}
                core[key] += "\n"
                self.assertEqual(
                    [f"core.{key}"],
                    fields_of(validate(data(SYSTEM_SERVICE, core=core))[1]),
                )

    def test_a_missing_core_block_is_reported(self):
        manifest = data(SYSTEM_SERVICE)
        del manifest["core"]
        self.assertEqual(["core"], fields_of(validate(manifest)[1]))


if __name__ == "__main__":
    unittest.main()
