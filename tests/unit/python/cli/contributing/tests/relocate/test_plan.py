# nocheck: test-layout -- fixtures spell old test locations on purpose
# covers: cli/contributing/tests/relocate/plan.py utils/tests/layout.py utils/roles/mapping.py
import unittest

from cli.contributing.tests.relocate.plan import (
    CollisionError,
    deepen,
    depth,
    moves,
    retargeter,
)
from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC

ROLES = frozenset({"svc-net-tor", "web-app-keycloak"})


class TestMoves(unittest.TestCase):
    def test_moves_single_role_tests_and_leaves_cross_role_ones(self):
        plan = moves(
            [
                "tests/integration/roles/svc-net-tor/test_torrc.py",
                "tests/integration/roles/meta/test_naming.py",
                "roles/web-app-keycloak/files/playwright/playwright.spec.js",
            ],
            ROLES,
            lambda _: False,
        )
        self.assertEqual(
            plan,
            {
                "tests/integration/roles/svc-net-tor/test_torrc.py": "roles/svc-net-tor/tests/integration/python/test_torrc.py",
                "roles/web-app-keycloak/files/playwright/playwright.spec.js": f"roles/web-app-keycloak/{ROLE_FILE_PLAYWRIGHT_SPEC}",
            },
        )

    def test_a_target_that_exists_is_a_collision(self):
        with self.assertRaisesRegex(CollisionError, "which exists"):
            moves(
                ["tests/lint/roles/svc-net-tor/test_a.py"],
                ROLES,
                {"roles/svc-net-tor/tests/lint/python/test_a.py"}.__contains__,
            )

    def test_two_tests_landing_on_one_path_are_a_collision(self):
        with self.assertRaisesRegex(CollisionError, "tests/lint/python/roles"):
            moves(
                [
                    "tests/lint/roles/svc-net-tor/test_a.py",
                    "tests/lint/python/roles/svc-net-tor/test_a.py",
                ],
                ROLES,
                lambda _: False,
            )


class TestDeepen(unittest.TestCase):
    def test_depth_counts_the_extra_levels(self):
        self.assertEqual(
            depth(
                "tests/lint/roles/r/test_a.py", "roles/r/tests/lint/python/test_a.py"
            ),
            1,
        )

    def test_python_root_climb_grows(self):
        self.assertEqual(
            deepen("ROOT = Path(__file__).resolve().parents[4]\n", ".py", 1),
            "ROOT = Path(__file__).resolve().parents[5]\n",
        )

    def test_php_root_climb_grows(self):
        self.assertEqual(
            deepen("dirname(__DIR__, 6)", ".php", 1), "dirname(__DIR__, 7)"
        )

    def test_javascript_root_climb_grows(self):
        self.assertEqual(
            deepen('path.resolve(__dirname, "../../roles")', ".js", 1),
            'path.resolve(__dirname, "../../../roles")',
        )

    def test_markdown_parent_link_grows(self):
        self.assertEqual(
            deepen("[cli](../../../test-e2e-cli/README.md) [x](./x.sh)", ".md", 1),
            "[cli](../../../../test-e2e-cli/README.md) [x](./x.sh)",
        )

    def test_no_move_down_keeps_the_text(self):
        self.assertEqual(deepen("parents[4]", ".py", 0), "parents[4]")


class TestRetarget(unittest.TestCase):
    def setUp(self):
        self.rewrite = retargeter(ROLES)

    def test_rewrites_a_directory_reference(self):
        self.assertEqual(
            self.rewrite(
                "make test test_paths=tests/integration/roles/svc-net-tor/sub"
            ),
            "make test test_paths=roles/svc-net-tor/tests/integration/python/sub",
        )

    def test_rewrites_a_language_tree(self):
        self.assertEqual(
            self.rewrite("tests/unit/javascript/roles/web-app-keycloak/a.test.js"),
            "roles/web-app-keycloak/tests/unit/javascript/a.test.js",
        )

    def test_follows_a_test_out_of_a_topic_folder(self):
        for old in (
            "tests/lint/ansible/tasks/roles/svc-net-tor/test_a.py",
            "tests/unit/python/agents/roles/web_app_keycloak/test_b.py",
        ):
            with self.subTest(old=old):
                new = moves([old], ROLES, lambda _: False)[old]
                self.assertEqual(self.rewrite(old), new)

    def test_rewrites_a_glob_over_every_language(self):
        self.assertEqual(
            self.rewrite("# covers: tests/unit/*/roles/svc-net-tor/**"),
            "# covers: roles/svc-net-tor/tests/unit/*/**",
        )

    def test_rewrites_a_python_package_spelling(self):
        self.assertEqual(
            self.rewrite("tests/unit/python/roles/web_app_keycloak/test_x.py"),
            "roles/web-app-keycloak/tests/unit/python/test_x.py",
        )

    def test_rewrites_a_file_reference(self):
        self.assertEqual(
            self.rewrite("see roles/web-app-keycloak/files/playwright/spec.js"),
            "see roles/web-app-keycloak/tests/e2e/playwright/spec.js",
        )

    def test_leaves_the_role_files_dir_alone(self):
        text = "sys.path.insert(0, 'roles/web-app-keycloak/files/python')"
        self.assertEqual(self.rewrite(text), text)

    def test_leaves_a_longer_role_name_alone(self):
        text = "tests/integration/roles/svc-net-tor-bridge/sub/test_b.py"
        self.assertEqual(self.rewrite(text), text)

    def test_leaves_a_cross_role_dir_alone(self):
        text = "tests/lint/roles/meta/test_naming.py"
        self.assertEqual(self.rewrite(text), text)

    def test_rewrites_role_relative_e2e_dirs(self):
        self.assertEqual(
            self.rewrite(
                "[spec](./files/playwright/a.js) find roles -path '*/files/test/*'"
            ),
            "[spec](./tests/e2e/playwright/a.js) find roles -path '*/tests/e2e/cli/*'",
        )

    def test_rewrites_a_dotted_module_name(self):
        self.assertEqual(
            self.rewrite(
                'import_module("tests.unit.python.roles.svc-net-tor.files.test_a")'
            ),
            'import_module("roles.svc-net-tor.tests.unit.python.files.test_a")',
        )

    def test_rewrites_segments_spread_over_lines(self):
        self.assertEqual(
            self.rewrite('ROLE\n    / "files"\n    / "test"\n    / "verify"'),
            'ROLE\n    / "tests"\n    / "e2e"\n    / "cli"\n    / "verify"',
        )

    def test_rewrites_e2e_dirs_spelled_as_segments(self):
        self.assertEqual(
            self.rewrite(
                'ROOT / "files" / "test" / "probe.py", ("files", "playwright")'
            ),
            'ROOT / "tests" / "e2e" / "cli" / "probe.py", ("tests", "e2e", "playwright")',
        )

    def test_leaves_a_file_named_like_the_dir_alone(self):
        text = "roles/test-e2e-playwright/files/playwright.config.js"
        self.assertEqual(self.rewrite(text), text)


if __name__ == "__main__":
    unittest.main()
