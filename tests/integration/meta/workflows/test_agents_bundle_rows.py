# covers: roles/** inventories/bundles/servers/agents/** .github/workflows/call-test-agents-local.yml
"""The rows of the agents bundle and the rows of the deploy matrix test everything.

A row the bundle does not deploy leaves the nightly agents run. That loses no
test only while the deploy matrix holds the row, and while every round of
every part still has a row that deploys it.
"""

from __future__ import annotations

import unittest

from cli.meta.ci import agents_parts, matrix, slots
from utils.github.variant import instructions
from utils.github.variant.axes import MODES


def _rows(modes: tuple[str, ...]) -> list[dict]:
    return matrix.candidates(modes=modes, whitelist="", priority="", lifecycles="")


def _key(row: dict) -> tuple[str, int]:
    return row["name"], row.get("variant") or 0


class TestAgentsBundleRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compose = _rows(("compose",))
        cls.held = agents_parts.held(cls.compose)
        cls.entries = [
            {
                "priority": "false",
                "covered": str(row.get("covered_by", 0)),
                "clone": "true" if row.get("clone") else "false",
                "id": str(row["id"]),
            }
            for row in cls.held
        ]
        present = {entry["id"] for entry in cls.entries}
        cls.night = [
            row
            for row, entry in zip(cls.held, cls.entries, strict=True)
            if not instructions.redundant(entry, present)
        ]

    def test_every_row_that_leaves_the_night_is_in_the_deploy_matrix(self) -> None:
        deployed = {_key(row) for row in _rows(MODES) if "compose" in row["modes"]}
        left = {_key(row) for row in self.compose} - {_key(row) for row in self.night}
        self.assertTrue(left)
        self.assertEqual(sorted(left - deployed), [])

    def test_every_round_of_every_part_has_a_row(self) -> None:
        planned = {
            (part.apps, index) for (_, index), part in agents_parts.places().items()
        }
        places = agents_parts.places()
        deployed = {(places[_key(row)].apps, _key(row)[1]) for row in self.night}
        self.assertEqual(
            {apps for apps, _ in planned}, {apps for _, apps in agents_parts.parts()}
        )
        self.assertEqual(sorted(planned - deployed), [])

    def test_every_browser_spec_the_bundle_deploys_has_its_own_row(self) -> None:
        listed = {_key(row) for row in self.compose}
        wanted = {
            key
            for key in agents_parts.places()
            if agents_parts.has_browser_spec(key[0]) and key in listed
        }
        self.assertEqual(sorted(wanted - {_key(row) for row in self.night}), [])

    def test_the_rows_fit_into_one_job_matrix(self) -> None:
        self.assertLessEqual(len(self.night), slots.MATRIX_JOB_CAP)


if __name__ == "__main__":
    unittest.main()
