# nocheck: test-layout -- fixtures spell old test locations on purpose
# covers: utils/tests/layout.py
import unittest

from utils.tests.layout import layout_error, misplaced, relocation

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
            "roles/web-app-keycloak/tests/e2e/playwright/playwright.spec.js",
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
        self.assertIsNone(
            layout_error("roles/r/tests/e2e/playwright/playwright.spec.js")
        )
        self.assertIn("no folder", layout_error("roles/r/tests/e2e/python/test_a.py"))

    def test_a_file_directly_below_the_kind_fails(self):
        self.assertIn("<language>", layout_error("roles/r/tests/unit/test_a.py"))

    def test_a_test_of_another_language_fails(self):
        self.assertIn(
            "javascript test", layout_error("roles/r/tests/unit/python/panel.test.js")
        )

    def test_a_fixture_of_another_language_passes(self):
        self.assertIsNone(layout_error("roles/r/tests/unit/python/fixtures/panel.js"))

    def test_a_shell_fixture_beside_python_tests_passes(self):
        self.assertIsNone(layout_error("roles/r/tests/unit/python/files/run.sh"))

    def test_paths_outside_role_tests_are_ignored(self):
        self.assertIsNone(layout_error("roles/r/files/python/a.py"))


if __name__ == "__main__":
    unittest.main()
