# covers: ** reason: the matrix builder starts git, a process observe cannot record
from __future__ import annotations

import io
import json
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout

from cli.meta.ci import agents_parts, matrix

TOOLS = ("web-app-git", "svc-db-sql")
PLATFORM = ("web-app-board", "svc-db-sql")
ROUNDS = {
    TOOLS: [
        (0, {"web-app-git": 0, "svc-db-sql": 0, "web-app-chat": 1}),
        (1, {"web-app-git": 1, "svc-db-sql": 0, "web-app-chat": 1}),
    ],
    PLATFORM: [
        (0, {"web-app-board": 0, "svc-db-sql": 0, "web-app-git": 0}),
        (1, {"web-app-board": 0, "svc-db-sql": 1}),
    ],
}
WITH_SPEC = {"web-app-git", "web-app-board"}


def _plan(*, primary_apps, **_kwargs):
    return [
        (index, f"plan-{index}", variants, tuple(variants), ())
        for index, variants in ROUNDS[tuple(primary_apps)]
    ]


def _row(name: str, variant: int, **extra) -> dict:
    return {
        "name": name,
        "variant": variant,
        "modes": ("compose",),
        "priority": False,
        "id": 1,
        "covered_by": 0,
        "clone": False,
        **extra,
    }


class _TwoParts(unittest.TestCase):
    def setUp(self) -> None:
        agents_parts.places.cache_clear()
        self.addCleanup(agents_parts.places.cache_clear)
        for name, value in (
            (
                "parts",
                mock.Mock(return_value=[("platform", PLATFORM), ("tools", TOOLS)]),
            ),
            ("plan_dev_inventory_matrix", _plan),
            ("has_browser_spec", WITH_SPEC.__contains__),
        ):
            patcher = mock.patch.object(agents_parts, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class TestPlaces(_TwoParts):
    def test_a_role_is_held_only_at_the_variant_its_round_deploys(self) -> None:
        self.assertEqual(
            set(agents_parts.places()),
            {
                ("web-app-git", 0),
                ("web-app-git", 1),
                ("web-app-board", 0),
                ("svc-db-sql", 0),
                ("svc-db-sql", 1),
                ("web-app-chat", 1),
            },
        )

    def test_the_part_that_names_a_role_goes_before_one_that_pulls_it_in(self) -> None:
        self.assertEqual(agents_parts.places()["web-app-git", 0].apps, TOOLS)

    def test_a_role_no_part_names_runs_where_it_is_pulled_in(self) -> None:
        self.assertEqual(agents_parts.places()["web-app-chat", 1].apps, TOOLS)


class TestHeld(_TwoParts):
    def test_a_row_outside_of_the_bundle_is_left_out(self) -> None:
        rows = [_row("web-app-shop", 0), _row("web-app-git", 1), _row("web-app-git", 2)]
        self.assertEqual(
            [(row["name"], row["variant"]) for row in agents_parts.held(rows)],
            [("web-app-git", 1)],
        )

    def test_a_row_carries_every_role_of_its_round(self) -> None:
        [row] = agents_parts.held([_row("web-app-board", 0)])
        self.assertEqual(
            set(row["deployed"]), {"web-app-board", "svc-db-sql", "web-app-git"}
        )
        self.assertEqual(
            matrix.with_deployed_services(row)["services"], row["deployed"]
        )

    def test_no_other_row_stands_in_for_a_browser_spec(self) -> None:
        [row] = agents_parts.held([_row("web-app-git", 0, covered_by=7, clone=True)])
        self.assertEqual((row["covered_by"], row["clone"]), (0, False))

    def test_a_role_without_a_spec_stays_covered(self) -> None:
        [row] = agents_parts.held([_row("svc-db-sql", 0, covered_by=7)])
        self.assertEqual(row["covered_by"], 7)


class TestRefuse(_TwoParts):
    def test_every_name_outside_of_the_bundle_is_reported(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            agents_parts.refuse("web-app-shop web-app-git#0 web-app-git#1,4")
        self.assertIn("web-app-shop, web-app-git#1,4;", str(caught.exception))

    def test_names_inside_of_the_bundle_pass(self) -> None:
        for tokens in ("", "__ALL__", "web-app-git web-app-chat#1"):
            with self.subTest(tokens=tokens):
                agents_parts.refuse(tokens)


class TestMatrix(_TwoParts):
    def _printed(self, *arguments: str) -> list[dict]:
        rows = [_row("web-app-shop", 0), _row("web-app-git", 1), _row("svc-db-sql", 1)]
        printed = io.StringIO()
        with (
            mock.patch.object(matrix.query, "discover_rows", return_value=rows),
            mock.patch.object(matrix.query, "row_modes", return_value=("compose",)),
            mock.patch.object(matrix, "deployed_rounds", return_value=((), (), ())),
            redirect_stdout(printed),
        ):
            matrix.main(["--index", "0", "--modes", "compose", *arguments])
        return json.loads(printed.getvalue())

    def test_the_switch_keeps_the_rows_of_the_bundle_and_names_their_part(self) -> None:
        self.assertEqual(
            [
                (
                    row["apps"],
                    row["variant"],
                    row["bundle_part"],
                    row["bundle_apps"],
                    row["browser_spec"],
                )
                for row in self._printed("--agents-bundle", "true")
            ],
            [
                ("svc-db-sql", "1", "platform", ",".join(PLATFORM), "false"),
                ("web-app-git", "1", "tools", ",".join(TOOLS), "true"),
            ],
        )

    def test_without_the_switch_every_row_stays(self) -> None:
        rows = self._printed()
        self.assertIn("web-app-shop", {row["apps"] for row in rows})
        self.assertNotIn("bundle_apps", rows[0])

    def test_a_typed_row_outside_of_the_bundle_aborts(self) -> None:
        for line in ("--named", "--priority"):
            with (
                self.subTest(line=line),
                self.assertRaises(SystemExit) as caught,
            ):
                self._printed("--agents-bundle", "true", line, "web-app-shop")
            self.assertIn("web-app-shop", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
