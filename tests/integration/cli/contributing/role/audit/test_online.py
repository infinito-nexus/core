from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from cli.contributing.role.audit.findings import TOPIC
from cli.contributing.role.audit.online import origin_slug, topic_findings
from utils.roles.custom import COMMUNITY_TOPIC

SLUG = "infinito-nexus/i8-role-notesexample"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class TestOnline(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "i8-role-notesexample"
        self.root.mkdir()
        _git(self.root, "init", "-q")

    def kinds(self, slug: str | None, topics: list[str]) -> list[str]:
        asked: list[str] = []

        def lookup(name: str) -> list[str]:
            asked.append(name)
            return topics

        findings = topic_findings(self.root, slug, lookup)
        self.assertEqual(
            [slug] if slug and self.root.name.startswith("i8-") else [], asked
        )
        return [finding.kind for finding in findings]

    def test_a_repository_carrying_the_topic_has_no_finding(self):
        self.assertEqual([], self.kinds(SLUG, ["ansible", COMMUNITY_TOPIC]))

    def test_a_missing_topic_is_reported(self):
        self.assertEqual([TOPIC], self.kinds(SLUG, ["ansible"]))

    def test_no_github_origin_is_reported(self):
        self.assertEqual([TOPIC], self.kinds(None, [COMMUNITY_TOPIC]))

    def test_a_product_repository_is_not_asked(self):
        self.root = self.root.rename(self.root.parent / "product")
        self.assertEqual([], self.kinds(SLUG, []))

    def test_the_origin_slug_is_read_from_https_and_ssh_remotes(self):
        cases = {
            f"https://github.com/{SLUG}.git": SLUG,
            f"git@github.com:{SLUG}.git": SLUG,
            f"https://gitlab.com/{SLUG}.git": None,
        }
        _git(self.root, "remote", "add", "origin", "https://example.org/x.git")
        for url, slug in cases.items():
            with self.subTest(url=url):
                _git(self.root, "remote", "set-url", "origin", url)
                self.assertEqual(slug, origin_slug(self.root))

    def test_no_origin_reads_as_none(self):
        self.assertIsNone(origin_slug(self.root))


if __name__ == "__main__":
    unittest.main()
