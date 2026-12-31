# covers: cli/contributing/changelog/extract/unnamed.py cli/contributing/changelog/extract/jumps.py
import unittest

from cli.contributing.changelog.extract.jumps import Jump
from cli.contributing.changelog.extract.unnamed import unnamed

GITEA = Jump("web-app-gitea", "gitea", "28.3.0-alpine", "28.5.0-alpine")


class TestUnnamed(unittest.TestCase):
    def test_a_line_with_the_role_and_the_new_version_names_the_jump(self) -> None:
        for jump, line in (
            (GITEA, "- *web-app-gitea*: 28.3.0 to 28.5.0"),
            (Jump("pkgmgr", "pkgmgr", "v2.0.4", "v2.4.0"), "- *pkgmgr*: 2.4.0"),
            (Jump("a", "a", "main", "7" * 40), "- *a*: main to commit 7777777"),
            (Jump("a", "a", "26-slim", "26-alpine"), "- *a*: now 26-alpine"),
            (
                Jump("Ansible", "community.docker", "5.4.0", "5.4.2"),
                "- Ansible: *community.docker* 5.4.0 to 5.4.2",
            ),
            (
                Jump("web-app-taiga", "gateway", "1.31.8-alpine", "1.31.11-alpine"),
                "- nginx 1.31.8 to 1.31.11: *web-app-littlejs*, *web-app-taiga*",
            ),
        ):
            with self.subTest(line=line):
                self.assertEqual([], unnamed([jump], line))

    def test_a_line_that_lacks_the_role_or_the_version_does_not(self) -> None:
        for text in (
            "",
            "- *web-app-gitea*: 28.3.0 to 28.5.01",
            "- *web-app-gitea*: 28.3.0 to 128.5.0",
            "- *web-app-gitea*: 28.3.0 to 28.5.0.1",
            "- *web-app-gitea-mcp*: 28.3.0 to 28.5.0",
            "- *web-app-gitea*: sign-in repaired\n- *web-app-gitlab*: 28.5.0",
        ):
            with self.subTest(text=text):
                self.assertEqual([GITEA], unnamed([GITEA], text))

    def test_a_changed_variant_alone_must_be_named_in_full(self) -> None:
        jump = Jump("a", "a", "26-bookworm", "26-slim")
        self.assertEqual([jump], unnamed([jump], "- *a*: 26"))

    def test_an_added_pin_is_no_jump(self) -> None:
        self.assertEqual([], unnamed([Jump("a", "a", None, "1.0")], ""))


if __name__ == "__main__":
    unittest.main()
