# covers: ansible.cfg meta/distros.yml meta/lifecycle.yml
from __future__ import annotations

import unittest
import unittest.mock
from pathlib import Path

from cli.build.docs.readme import overview
from cli.build.docs.readme.official import OfficialRole
from cli.build.docs.readme.overview import (
    ANCHOR_HEADING,
    OFFICIAL_HEADING,
    SECTION_HEADING,
    _cell,
    build_official_table,
    build_section,
    replace_section,
)

_IN_TREE = "| in-tree |"
_ROLE = OfficialRole(
    name="web-app-demo",
    tier="official",
    status="verified",
    version="v1.2.0",
    commit="7dec9a5f944c6afebc088e986a6f3b3d33496c2d",
    core="v17.0.0",
    license="MIT",
    repository="https://github.com/acme/i8-role-demo.git",
    description="Demo | app.",
)

_README = f"""# Repo

Intro.

{ANCHOR_HEADING}

Body.

## Guides 📚

More.
"""


class TestReplaceSection(unittest.TestCase):
    def test_inserts_below_anchor_before_next_heading(self) -> None:
        result = replace_section(_README, "| a |")
        self.assertGreater(result.index(SECTION_HEADING), result.index(ANCHOR_HEADING))
        self.assertLess(result.index(SECTION_HEADING), result.index("## Guides 📚"))
        self.assertIn("| a |", result)

    def test_replaces_existing_section_only(self) -> None:
        first = replace_section(_README, "| old |")
        second = replace_section(first, "| new |")
        self.assertNotIn("| old |", second)
        self.assertIn("| new |", second)
        self.assertEqual(second.count(SECTION_HEADING), 1)
        self.assertIn("## Guides 📚", second)

    def test_idempotent(self) -> None:
        first = replace_section(_README, "| t |")
        self.assertEqual(replace_section(first, "| t |"), first)

    def test_missing_anchor_raises(self) -> None:
        with self.assertRaises(ValueError):
            replace_section("# Repo\n\nNo anchor.\n", "| t |")


class TestCell(unittest.TestCase):
    def test_escapes_pipes_and_collapses_whitespace(self) -> None:
        self.assertEqual(_cell("a | b\nc"), "a \\| b c")


class TestBuildSection(unittest.TestCase):
    def _section(self, roles: list[OfficialRole]) -> str:
        with (
            unittest.mock.patch.object(overview, "build_table", return_value=_IN_TREE),
            unittest.mock.patch.object(overview, "official_roles", return_value=roles),
        ):
            return build_section(Path("roles"))

    def test_empty_registry_keeps_only_the_in_tree_table(self) -> None:
        self.assertEqual(_IN_TREE, self._section([]))

    def test_registry_roles_follow_the_in_tree_table(self) -> None:
        section = self._section([_ROLE])
        self.assertLess(section.index(_IN_TREE), section.index(OFFICIAL_HEADING))
        self.assertIn(build_official_table([_ROLE]), section)

    def test_section_stays_inside_the_managed_block(self) -> None:
        readme = replace_section(_README, self._section([_ROLE]))
        self.assertEqual(replace_section(readme, self._section([])).count("###"), 0)


class TestBuildOfficialTable(unittest.TestCase):
    def test_one_row_per_role_linked_to_its_repository(self) -> None:
        header, _rule, row = build_official_table([_ROLE]).splitlines()
        self.assertEqual(header.count("|"), row.count("|") - row.count("\\|"))
        self.assertTrue(row.startswith(f"| [{_ROLE.name}]({_ROLE.repository}) |"))
        self.assertIn(_cell(_ROLE.description), row)

    def test_no_roles_leaves_only_the_header(self) -> None:
        self.assertEqual(2, len(build_official_table([]).splitlines()))


if __name__ == "__main__":
    unittest.main()
