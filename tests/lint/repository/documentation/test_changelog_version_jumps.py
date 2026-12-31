"""Lint that the changelog names every version jump of every role."""

from __future__ import annotations

import unittest
from concurrent.futures import ThreadPoolExecutor

from cli.contributing.changelog.extract import jumps
from cli.contributing.changelog.extract.unnamed import (
    Release,
    entries,
    releases,
    unnamed,
)

from . import PROJECT_ROOT


def _missing(release: Release) -> list[str]:
    found = jumps.extract(PROJECT_ROOT, release.base, release.head)
    return jumps.lines(unnamed(found, release.text))


class TestChangelogVersionJumps(unittest.TestCase):
    def test_every_entry_names_the_jumps_of_its_release(self) -> None:
        checked = releases(PROJECT_ROOT, entries(PROJECT_ROOT))
        self.assertTrue(
            checked,
            "this checkout carries no release tag, so no version jump can be "
            "checked; fetch the tags (git fetch --tags)",
        )
        with ThreadPoolExecutor() as pool:
            for release, missing in zip(
                checked, pool.map(_missing, checked), strict=True
            ):
                with self.subTest(version=release.version):
                    self.assertEqual(
                        [],
                        missing,
                        f"the changelog entry of {release.version} leaves out "
                        f"version jumps since {release.base}; add these lines "
                        f"to its list 'Version jumps':\n" + "\n".join(missing),
                    )


if __name__ == "__main__":
    unittest.main()
