from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text, repository_files
from utils.tests.layout import LANGUAGES, layout_error, misplaced

from . import PROJECT_ROOT

ROLES = frozenset(
    entry.name for entry in (PROJECT_ROOT / "roles").iterdir() if entry.is_dir()
)
REFERENCE_SUFFIXES = (
    ".py",
    ".sh",
    ".yml",
    ".yaml",
    ".j2",
    ".js",
    ".json",
    ".toml",
    ".mk",
    ".cfg",
    ".ini",
    ".md",
)
SOURCE_SUFFIXES = tuple(
    suffix for suffixes in LANGUAGES.values() for suffix in suffixes
)
REFERENCE_NAMES = frozenset({"Makefile"})
HISTORY = ("docs/requirements/", "docs/architecture/decisions/", "CHANGELOG")
_ROLE_ALTERNATION = "|".join(
    sorted((re.escape(role) for role in ROLES), key=len, reverse=True)
)
_OLD_REFERENCE = re.compile(
    rf"tests/(?:unit/(?:python|php|javascript|ruby)/|integration/|lint/)roles/(?:{_ROLE_ALTERNATION})\b"
    r"|files/playwright\b|files/test/"
)
_COVERS = re.compile(r"^\s*(?:#|//|\*)\s*covers:\s*(?P<values>.*)$", re.MULTILINE)
_COVERED_ROLE = re.compile(r"(?:^|\s)roles/(?P<role>[^/\s]+)/")


def _references(rel: str) -> bool:
    return rel.endswith(REFERENCE_SUFFIXES) or rel.rsplit("/", 1)[-1] in REFERENCE_NAMES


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
            "(roles/<role>/tests/<kind>/<language>/); move these with git mv:\n  "
            + "\n  ".join(lines),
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
        hits = []
        for rel in repository_files():
            if rel.startswith(HISTORY) or not _references(rel):
                continue
            text = read_text(str(PROJECT_ROOT / rel))
            if "roles/" not in text and "files/" not in text:
                continue
            hits.extend(
                f"{rel}:{text.count(chr(10), 0, match.start()) + 1}: {match.group(0)}"
                for match in _OLD_REFERENCE.finditer(text)
            )
        self.assertFalse(
            hits,
            "these name a test location that no longer exists:\n  " + "\n  ".join(hits),
        )

    def test_a_role_local_test_covers_only_its_role(self) -> None:
        foreign = []
        for rel in repository_files():
            parts = rel.split("/")
            if (
                len(parts) < 4
                or parts[0] != "roles"
                or parts[2] != "tests"
                or not rel.endswith(SOURCE_SUFFIXES)
            ):
                continue
            role = parts[1]
            for match in _COVERS.finditer(read_text(str(PROJECT_ROOT / rel))):
                others = {
                    hit.group("role")
                    for hit in _COVERED_ROLE.finditer(match.group("values"))
                } - {role}
                foreign.extend(
                    f"{rel} covers roles/{other}/" for other in sorted(others)
                )
        self.assertFalse(
            foreign,
            "a test covering more than its own role is cross-role and lives under tests/:\n  "
            + "\n  ".join(foreign),
        )


if __name__ == "__main__":
    unittest.main()
