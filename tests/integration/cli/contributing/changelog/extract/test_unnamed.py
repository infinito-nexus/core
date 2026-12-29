# covers: cli/contributing/changelog/extract/unnamed.py cli/contributing/changelog/extract/git.py
import tempfile
import unittest
from pathlib import Path

from cli.contributing.changelog.extract.jumps import extract, lines
from cli.contributing.changelog.extract.unnamed import entries, releases, unnamed
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._repo import FixtureRepo

SERVICES = f"roles/web-app-x/{ROLE_FILE_META_SERVICES}"


class TestReleases(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = FixtureRepo(Path(tmp.name))
        self.root = self.repo.root
        self.pin("1.0")
        self.release("1.0.0", tag=True)

    def pin(self, version: str) -> None:
        self.repo.write(SERVICES, f"x:\n  version: '{version}'\n")

    def release(self, *versions: str, tag: bool) -> None:
        body = "".join(f"## [{v}] - 2026-01-01\n\n- Text\n\n" for v in versions)
        self.repo.write("CHANGELOG.md", f"# Changelog\n\n{body}")
        self.repo.commit(f"Release version {versions[0]}")
        if tag:
            self.repo.git("tag", f"v{versions[0]}")

    def missing(self) -> dict[str, list[str]]:
        return {
            release.version: lines(
                unnamed(extract(self.root, release.base, release.head), release.text)
            )
            for release in releases(self.root, entries(self.root))
        }

    def test_a_tagged_release_counts_from_the_tag_before_it(self) -> None:
        self.pin("1.1")
        self.release("1.1.0", "1.0.0", tag=True)
        self.pin("9.9")
        self.repo.commit("a later update")
        self.assertEqual({"1.1.0": ["- *web-app-x*: 1.0 to 1.1"]}, self.missing())

    def test_a_release_without_a_tag_counts_up_to_the_staged_tree(self) -> None:
        self.pin("1.1")
        self.release("1.1.0", "1.0.0", tag=False)
        self.pin("1.2")
        self.repo.git("add", "--all")
        self.assertEqual({"1.1.0": ["- *web-app-x*: 1.0 to 1.2"]}, self.missing())

    def test_an_entry_of_a_pre_release_is_not_compared(self) -> None:
        self.pin("1.1")
        self.release("1.1.0-rc1", "1.0.0", tag=False)
        self.assertEqual({}, self.missing())

    def test_an_older_version_without_a_tag_joins_the_next_one(self) -> None:
        self.pin("1.3")
        self.repo.write(
            "CHANGELOG.md",
            "## [1.3.0] - 2026-01-03\n\n- Text\n\n"
            "## [1.2.0] - 2026-01-02\n\n- *web-app-x*: 1.0 to 1.3\n",
        )
        self.repo.commit("Release version 1.3.0")
        self.repo.git("tag", "v1.3.0")
        self.assertEqual({"1.3.0": []}, self.missing())

    def test_an_archived_entry_counts_too(self) -> None:
        self.pin("1.1")
        self.release("1.1.0", tag=True)
        self.repo.write(
            "docs/changelog/001.001.000-2026-01-01.md", "- *web-app-x*: 1.0 to 1.1\n"
        )
        self.repo.write("CHANGELOG.md", "## [1.2.0] - 2026-01-02\n\n- Text\n")
        self.repo.commit("Release version 1.2.0")
        self.assertEqual({"1.1.0": [], "1.2.0": []}, self.missing())


if __name__ == "__main__":
    unittest.main()
