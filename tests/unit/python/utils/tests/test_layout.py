# nocheck: test-layout -- fixtures spell old test locations on purpose
# covers: utils/tests/layout.py utils/roles/mapping.py
import unittest

from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC
from utils.tests.layout import (
    below_tests,
    is_static_test_path,
    layout_error,
    misplaced,
    old_reference,
    relocation,
)

ROLES = frozenset({"web-app-keycloak", "svc-net-tor"})


class TestRelocation(unittest.TestCase):
    def test_a_unit_test_keeps_its_language_below_the_role(self):
        self.assertEqual(
            relocation(
                "tests/unit/javascript/roles/web-app-keycloak/files/panel.test.js",
                ROLES,
            ),
            "roles/web-app-keycloak/tests/unit/javascript/files/panel.test.js",
        )

    def test_an_integration_test_without_language_goes_below_python(self):
        self.assertEqual(
            relocation("tests/integration/roles/svc-net-tor/test_torrc.py", ROLES),
            "roles/svc-net-tor/tests/integration/python/test_torrc.py",
        )

    def test_a_python_package_spelling_names_its_role(self):
        self.assertEqual(
            relocation("tests/unit/python/roles/web_app_keycloak/test_kcadm.py", ROLES),
            "roles/web-app-keycloak/tests/unit/python/test_kcadm.py",
        )

    def test_a_role_folder_below_a_topic_folder_moves_with_the_topic(self):
        self.assertEqual(
            relocation(
                "tests/lint/ansible/roles/web-app-keycloak/test_realm.py", ROLES
            ),
            "roles/web-app-keycloak/tests/lint/python/ansible/test_realm.py",
        )

    def test_a_cross_role_folder_stays(self):
        self.assertIsNone(
            relocation("tests/integration/roles/meta/test_naming.py", ROLES)
        )

    def test_a_folder_naming_no_existing_role_stays(self):
        self.assertIsNone(relocation("tests/lint/roles/web-app-gone/test_x.py", ROLES))

    def test_a_file_directly_below_roles_stays(self):
        self.assertIsNone(relocation("tests/unit/python/roles/__init__.py", ROLES))

    def test_playwright_specs_move_below_e2e(self):
        self.assertEqual(
            relocation(
                "roles/web-app-keycloak/files/playwright/playwright.spec.js", ROLES
            ),
            f"roles/web-app-keycloak/{ROLE_FILE_PLAYWRIGHT_SPEC}",
        )

    def test_cli_tests_move_below_e2e_cli(self):
        self.assertEqual(
            relocation("roles/svc-net-tor/files/test/test.sh", ROLES),
            "roles/svc-net-tor/tests/e2e/cli/test.sh",
        )

    def test_a_role_local_test_is_in_place(self):
        self.assertIsNone(
            relocation("roles/svc-net-tor/tests/unit/python/test_x.py", ROLES)
        )

    def test_misplaced_maps_only_old_locations(self):
        self.assertEqual(
            misplaced(
                ["tests/lint/roles/svc-net-tor/test_x.py", "tests/lint/test_y.py"],
                ROLES,
            ),
            {
                "tests/lint/roles/svc-net-tor/test_x.py": "roles/svc-net-tor/tests/lint/python/test_x.py"
            },
        )


class TestLayoutError(unittest.TestCase):
    def test_a_fitting_path_passes(self):
        self.assertIsNone(layout_error("roles/r/tests/unit/python/files/test_a.py"))

    def test_an_unknown_kind_fails(self):
        self.assertIn(
            "no test kind", layout_error("roles/r/tests/smoke/python/test_a.py")
        )

    def test_an_unknown_language_fails(self):
        self.assertIn("no folder", layout_error("roles/r/tests/unit/go/a_test.go"))

    def test_e2e_takes_runner_folders(self):
        self.assertIsNone(layout_error(f"roles/r/{ROLE_FILE_PLAYWRIGHT_SPEC}"))
        self.assertIn("no folder", layout_error("roles/r/tests/e2e/python/test_a.py"))

    def test_a_file_directly_below_the_kind_fails(self):
        self.assertIn("<language>", layout_error("roles/r/tests/unit/test_a.py"))

    def test_a_test_of_another_language_fails(self):
        self.assertIn(
            "javascript test", layout_error("roles/r/tests/unit/python/panel.test.js")
        )

    def test_a_python_test_below_shell_which_no_suite_collects_fails(self):
        self.assertIn(
            "python test", layout_error("roles/r/tests/integration/shell/test_a.py")
        )

    def test_a_python_helper_of_a_cli_test_passes(self):
        self.assertIsNone(layout_error("roles/r/tests/e2e/cli/test_drill.py"))

    def test_a_fixture_of_another_language_passes(self):
        self.assertIsNone(layout_error("roles/r/tests/unit/python/fixtures/panel.js"))

    def test_a_shell_fixture_beside_python_tests_passes(self):
        self.assertIsNone(layout_error("roles/r/tests/unit/python/files/run.sh"))

    def test_paths_outside_role_tests_are_ignored(self):
        self.assertIsNone(layout_error("roles/r/files/python/a.py"))


class TestOldReference(unittest.TestCase):
    def test_an_old_spec_directory_matches(self):
        self.assertIsNotNone(
            old_reference(ROLES).search("roles/svc-net-tor/files/playwright/a.js")
        )

    def test_a_unit_test_mirror_of_files_does_not_match(self):
        self.assertIsNone(
            old_reference(ROLES).search(
                "roles/svc-net-tor/tests/unit/javascript/files/playwright/a.test.js"
            )
        )

    def test_a_longer_folder_name_ending_in_files_does_not_match(self):
        self.assertIsNone(
            old_reference(ROLES).search("config/profiles/test/settings.yml")
        )


class TestIsStaticTestPath(unittest.TestCase):
    def test_top_level_and_role_local_tests_count(self):
        for rel in (
            "tests/unit/python/test_a.py",
            "tests/utils/helper.py",
            "roles/r/tests/lint/python/a.py",
            "roles/r/tests/external/python/a.py",
        ):
            with self.subTest(rel=rel):
                self.assertTrue(is_static_test_path(rel))

    def test_role_code_and_a_role_named_tests_do_not_count(self):
        for rel in (
            "roles/r/files/tests.py",
            "roles/tests/files/a.py",
            "roles/r/tests",
        ):
            with self.subTest(rel=rel):
                self.assertFalse(is_static_test_path(rel))

    def test_an_end_to_end_test_a_deploy_ships_does_not_count(self):
        for rel in (
            f"roles/r/{ROLE_FILE_PLAYWRIGHT_SPEC}",
            "roles/r/tests/e2e/cli/drill.py",
        ):
            with self.subTest(rel=rel):
                self.assertFalse(is_static_test_path(rel))


class TestBelowTests(unittest.TestCase):
    def test_both_trees_start_with_the_kind(self):
        for rel in (
            "tests/unit/php/ATest.php",
            "roles/r/tests/unit/php/ATest.php",
        ):
            with self.subTest(rel=rel):
                self.assertEqual(below_tests(rel), ["unit", "php", "ATest.php"])

    def test_role_code_lies_in_no_test_tree(self):
        self.assertEqual(below_tests("roles/tests/files/a.py"), [])


if __name__ == "__main__":
    unittest.main()
