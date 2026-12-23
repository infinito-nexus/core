# covers: ansible.cfg meta/distros.yml meta/lifecycle.yml
from __future__ import annotations

import io
import os
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout

from cli.meta.ci import plan
from tests.utils.ci.staged_roles import DEPLOYED, OUTSIDE, stage_roles
from utils.symbol_glossary import keycap, to_emoji


def _entry(
    app: str,
    variant: str,
    mode: str,
    *,
    network: str = "clearnet",
    priority: bool = False,
    identifier: str = "0",
    covered: str = "0",
    clone: bool = False,
    instructions: str = "",
) -> dict:
    return {
        "apps": app,
        "variant": variant,
        "mode": mode,
        "network": network,
        "vpn": "true" if mode == "swarm" else "false",
        "disable": "",
        "priority": "true" if priority else "false",
        "instructions": instructions,
        "id": identifier,
        "covered": covered,
        "clone": "true" if clone else "false",
        "distro": "debian",
        "filesystem": "zfs",
        "architecture": "arm64",
        "label": f"{to_emoji(mode)}{app} {variant}",
    }


_PRIORITY = [
    _entry("web-app-a", "0", "compose", network="tor", priority=True, identifier="3")
]
_REGULAR = [
    _entry("web-app-b", "0", "swarm", network="multi", identifier="5"),
    _entry("web-app-b", "1", "compose", identifier="9"),
]
_CUT = [_entry("web-app-c", "0", "compose", identifier="11", covered="5")]
_ENTRIES = _PRIORITY + _REGULAR + _CUT


class TestCells(unittest.TestCase):
    def test_a_row_in_a_chunk_reports_that_batch_as_its_keycap(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        batch = plan._COLUMNS.index("batch")
        self.assertEqual(
            [row[batch] for row in rows], [keycap(0), keycap(1), keycap(1), ""]
        )

    def test_a_priority_row_is_starred_not_ticked(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        status = plan._COLUMNS.index("triggered")
        self.assertEqual(rows[0][status], to_emoji("priority"))
        self.assertEqual(rows[1][status], to_emoji("enabled"))

    def test_a_row_outside_the_sweep_is_marked_disabled(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY])
        self.assertEqual(
            rows[1][plan._COLUMNS.index("triggered")], to_emoji("disabled")
        )
        self.assertEqual(rows[1][plan._COLUMNS.index("batch")], "")

    def test_a_priority_row_the_budget_missed_keeps_its_star(self) -> None:
        rows = plan.cells(_ENTRIES, [_REGULAR])
        status = plan._COLUMNS.index("triggered")
        self.assertEqual(rows[0][status], to_emoji("priority") + to_emoji("disabled"))
        self.assertEqual(rows[0][plan._COLUMNS.index("batch")], "")

    def test_a_clone_is_named_in_its_own_column(self) -> None:
        entries = [*_ENTRIES, _entry("web-app-d", "0", "compose", clone=True)]
        rows = plan.cells(entries, [_PRIORITY, _REGULAR])
        clone = plan._COLUMNS.index("clone")
        self.assertEqual(rows[0][clone], "")
        self.assertEqual(rows[-1][clone], to_emoji("clone"))

    def test_the_instructions_column_names_the_mode_the_replay_runs_in(self) -> None:
        entries = [
            *_ENTRIES,
            _entry("web-app-d", "0", "swarm", instructions="compose"),
        ]
        rows = plan.cells(entries, [_PRIORITY, _REGULAR])
        column = plan._COLUMNS.index("instructions")
        self.assertEqual(rows[0][column], "")
        self.assertEqual(rows[-1][column], to_emoji("compose"))

    def test_the_mode_is_rendered_as_its_glyph(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        mode = plan._COLUMNS.index("mode")
        self.assertEqual(rows[0][mode], to_emoji("compose"))
        self.assertEqual(rows[1][mode], to_emoji("swarm"))

    def test_a_covered_row_names_the_row_number_that_covers_it(self) -> None:
        covered = plan._COLUMNS.index("covered_by")
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        self.assertEqual(rows[0][covered], "")
        self.assertEqual(rows[3][covered], "2")

    def test_a_covered_row_is_cut_instead_of_deployed(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        self.assertEqual(
            rows[3][plan._COLUMNS.index("triggered")], to_emoji("redundant")
        )
        self.assertEqual(rows[3][plan._COLUMNS.index("batch")], "")

    def test_a_clone_is_cut_as_well(self) -> None:
        entries = [*_ENTRIES, _entry("web-app-d", "0", "compose", clone=True)]
        rows = plan.cells(entries, [_PRIORITY, _REGULAR])
        self.assertEqual(
            rows[-1][plan._COLUMNS.index("triggered")], to_emoji("redundant")
        )

    def test_a_pinned_clone_stays_in_the_run(self) -> None:
        entries = [_entry("web-app-d", "0", "compose", priority=True, clone=True)]
        rows = plan.cells(entries, [entries])
        self.assertEqual(
            rows[0][plan._COLUMNS.index("triggered")], to_emoji("priority")
        )

    def test_the_id_counts_the_rows_even_when_discovery_ids_repeat(self) -> None:
        identifier = plan._COLUMNS.index("id")
        entries = [*_ENTRIES, _entry("web-app-a", "0", "swarm", identifier="3")]
        rows = plan.cells(entries, [_PRIORITY, _REGULAR])
        self.assertEqual([row[identifier] for row in rows], ["1", "2", "3", "4", "5"])

    def test_the_network_mode_is_rendered_as_its_glyph(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        network = plan._COLUMNS.index("network")
        self.assertEqual(rows[0][network], to_emoji("tor"))
        self.assertEqual(rows[1][network], to_emoji("multi"))
        self.assertEqual(rows[2][network], to_emoji("clearnet"))

    def test_each_network_mode_of_one_row_reports_its_own_chunk(self) -> None:
        tor = _entry("web-app-a", "0", "compose", network="tor", priority=True)
        multi = _entry("web-app-a", "0", "compose", network="multi", priority=True)
        rows = plan.cells([tor, multi], [[tor]])
        batch = plan._COLUMNS.index("batch")
        self.assertEqual([row[batch] for row in rows], [keycap(0), ""])

    def test_every_row_carries_its_own_distro_and_filesystem_glyph(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        distro = plan._COLUMNS.index("distro")
        filesystem = plan._COLUMNS.index("filesystem")
        self.assertTrue(all(row[distro] == to_emoji("debian") for row in rows))
        self.assertTrue(all(row[filesystem] == to_emoji("zfs") for row in rows))

    def test_every_row_carries_its_architecture_glyph(self) -> None:
        rows = plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])
        architecture = plan._COLUMNS.index("architecture")
        self.assertTrue(all(row[architecture] == to_emoji("arm64") for row in rows))


class TestRender(unittest.TestCase):
    def _rows(self) -> list[tuple[str, ...]]:
        return plan.cells(_ENTRIES, [_PRIORITY, _REGULAR])

    def test_markdown_is_one_table_with_a_batch_column(self) -> None:
        out = plan.render_markdown("sweep 0", self._rows())
        self.assertEqual(out.count("| ---"), 0)
        self.assertEqual(out.count("\n|---"), 1)
        self.assertIn(f"{to_emoji('batch')} Batch", out)
        self.assertIn("web-app-a", out)

    def test_the_network_column_is_headed_by_the_multi_glyph(self) -> None:
        out = plan.render_markdown("sweep 0", self._rows())
        self.assertIn(f"{to_emoji('multi')} Network", out)

    def test_markdown_keeps_one_line_per_row(self) -> None:
        out = plan.render_markdown("sweep 0", self._rows())
        body = [line for line in out.splitlines() if line.startswith("| web")]
        self.assertEqual(len(body), 0)
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith("| ")]), 5)

    def test_cli_pads_to_display_width(self) -> None:
        out = plan.render_cli("sweep 0", self._rows())
        lines = out.splitlines()
        self.assertEqual(lines[0], "sweep 0")
        self.assertTrue(lines[2].startswith("---"))
        self.assertEqual(len(lines), 3 + len(_ENTRIES))


class TestDroppedRoles(unittest.TestCase):
    _CHUNKS = (_PRIORITY, _REGULAR)

    def setUp(self) -> None:
        stage_roles(self, {"web-app-a": "beta", **OUTSIDE})

    def _plan(self, *argv: str) -> str:
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ),
            mock.patch.object(plan.matrix, "entries_of", return_value=_ENTRIES),
            mock.patch.object(plan.matrix, "chunks_of", return_value=self._CHUNKS),
            redirect_stdout(out),
        ):
            plan.main(["--lifecycles", DEPLOYED, "--sweep", "0", *argv])
        return out.getvalue()

    def test_the_plan_names_every_dropped_role_below_its_table(self) -> None:
        lines = self._plan(
            "--priority",
            "web-app-a web-app-mirofish dsk-mcp-remote",
            "--whitelist",
            "web-app-mirofish",
        ).splitlines()
        self.assertEqual(lines[-2], "")
        self.assertEqual(
            lines[-1],
            "not deployed: web-app-mirofish (pre-alpha), dsk-mcp-remote (pre-alpha); "
            f"the lifecycles of this run are {DEPLOYED}",
        )

    def test_a_plan_that_drops_no_role_is_the_table_alone(self) -> None:
        table = plan.render_markdown(
            plan._title(self._CHUNKS, 0), plan.cells(_ENTRIES, self._CHUNKS)
        )
        self.assertEqual(
            self._plan("--priority", "web-app-a", "--whitelist", "web-app-a"),
            f"{table}\n",
        )


if __name__ == "__main__":
    unittest.main()
