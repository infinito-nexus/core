# covers: cli/contributing/changelog/extract/jumps.py
import unittest

from cli.contributing.changelog.extract.jumps import Jump, lines, section


class TestLines(unittest.TestCase):
    def test_one_line_per_role_with_the_main_group_unnamed(self) -> None:
        jumps = [
            Jump("web-app-gitea", "gitea", "28.2.0", "28.3.0"),
            Jump("web-app-gitea", "mcp", "1.10.0", "1.13.0"),
            Jump("web-app-gitlab", "shell", "v19.5.1", "v19.5.3"),
            Jump("web-app-gitlab", "sidekiq", "v19.5.1", "v19.5.3"),
        ]
        self.assertEqual(
            lines(jumps),
            [
                "- *web-app-gitea*: 28.2.0 to 28.3.0, mcp 1.10.0 to 1.13.0",
                "- *web-app-gitlab*: v19.5.1 to v19.5.3",
            ],
        )

    def test_a_shared_variant_suffix_is_dropped(self) -> None:
        jumps = [Jump("svc-db-redis", "redis", "8.10.2-alpine", "8.10.3-alpine")]
        self.assertEqual(lines(jumps), ["- *svc-db-redis*: 8.10.2 to 8.10.3"])

    def test_added_pins_and_commits_read_plainly(self) -> None:
        jumps = [
            Jump("Python", "ansible", None, "14.4.0"),
            Jump("web-app-discourse", "discourse", "main", "7" * 40),
        ]
        self.assertEqual(
            lines(jumps),
            [
                "- Python: ansible new at 14.4.0",
                "- *web-app-discourse*: main to commit 7777777",
            ],
        )

    def test_section_names_the_base_version(self) -> None:
        text = section([Jump("pkgmgr", "pkgmgr", "v2.0.4", "v2.4.0")], "v16.2.3")
        self.assertTrue(text.startswith("Version jumps (net since 16.2.3):\n\n"))


if __name__ == "__main__":
    unittest.main()
