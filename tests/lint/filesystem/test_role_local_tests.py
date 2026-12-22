# nocheck: test-layout -- the reference pattern spells the old test locations
from __future__ import annotations

import unittest

from utils.cache.files import read_text, repository_files
from utils.tests.layout import (
    HISTORY,
    KEEP_MARKER,
    layout_error,
    misplaced,
    old_reference,
)

from . import PROJECT_ROOT

ROLES = frozenset(
    entry.name for entry in (PROJECT_ROOT / "roles").iterdir() if entry.is_dir()
)
REFERENCE_STARTS = ("tests/", "tests.", "files/", '"files"')
RELOCATE = "python3 -m cli.contributing.tests.relocate --apply"
_OLD_REFERENCE = old_reference(ROLES)


def _references(rel: str) -> list[str]:
    try:
        text = read_text(str(PROJECT_ROOT / rel))
    except (UnicodeDecodeError, IsADirectoryError):
        return []
    if KEEP_MARKER in text or not any(start in text for start in REFERENCE_STARTS):
        return []
    return [
        f"{rel}:{text.count(chr(10), 0, match.start()) + 1}: {match.group(0)}"
        for match in _OLD_REFERENCE.finditer(text)
    ]


class TestRoleLocalTests(unittest.TestCase):
    def test_no_single_role_test_at_an_old_location(self) -> None:
        rels = repository_files()
        present = frozenset(rels)
        moved = misplaced(rels, ROLES)
        lines = [
            f"{old}\n    belongs at {new}"
            + ("\n    and that file exists: merge the two" if new in present else "")
            for old, new in sorted(moved.items())
        ]
        self.assertFalse(
            lines,
            "a test of one role lives in that role, sorted by kind and language "
            "(roles/<role>/tests/<kind>/<language>/); move these with git mv, or "
            f"all of them with {RELOCATE}:\n  " + "\n  ".join(lines),
        )

    def test_role_tests_follow_kind_and_language(self) -> None:
        errors = [
            f"{rel}: {error}"
            for rel in repository_files()
            if (error := layout_error(rel)) is not None
        ]
        self.assertFalse(
            errors, "role-local tests out of layout:\n  " + "\n  ".join(errors)
        )

    def test_no_reference_to_an_old_location(self) -> None:
        hits = [
            hit
            for rel in repository_files()
            if not rel.startswith(HISTORY)
            for hit in _references(rel)
        ]
        self.assertFalse(
            hits,
            f"these name a test location that no longer exists; {RELOCATE} "
            "rewrites them:\n  " + "\n  ".join(hits),
        )


if __name__ == "__main__":
    unittest.main()
