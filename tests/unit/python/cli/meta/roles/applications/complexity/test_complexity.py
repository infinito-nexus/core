# covers: ansible.cfg default.env meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import io
import tempfile
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout
from pathlib import Path

from cli.meta.roles.applications.complexity.cli import (
    main,
)
from cli.meta.roles.applications.complexity.model import (
    compute_complexity_rows,
)
from cli.meta.roles.applications.complexity.render import (
    _bool_cell,
    render_table,
)
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
)
from utils.symbol_glossary import to_emoji

from ._helpers import _mk_role


class TestComplexityRows(unittest.TestCase):
    def _build_chain_roles(self, roles_dir: Path) -> None:
        _mk_role(
            roles_dir,
            "r1",
            "r1:\n  enabled: true\n  shared: true\n",
        )
        _mk_role(
            roles_dir,
            "r2",
            (
                "r2:\n  enabled: true\n  shared: true\n"
                "r1:\n  enabled: true\n  shared: true\n"
            ),
        )
        _mk_role(
            roles_dir,
            "r3",
            (
                "r3:\n  enabled: true\n  shared: true\n"
                "r2:\n  enabled: true\n  shared: true\n"
            ),
        )

    def test_in_main_defaults_present_off_git_and_renders_column(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_chain_roles(roles_dir)
            rows = compute_complexity_rows(roles_dir)
            self.assertTrue(all(r.in_main for r in rows))
            self.assertIn(
                to_emoji("in_main"), render_table(rows, symbol=True).splitlines()[0]
            )
        self.assertEqual(
            _bool_cell(rows[0]._replace(in_main=False).in_main, symbol=True),
            to_emoji("disabled"),
        )

    def test_chain_default_sort_by_points(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_chain_roles(roles_dir)

            rows = compute_complexity_rows(roles_dir)
            rows.sort(key=lambda r: (r[1], r[0]))

            self.assertEqual([r[0] for r in rows], ["r1", "r2", "r3"])
            self.assertEqual([r[1] for r in rows], [0, 1, 2])
            self.assertEqual(rows[0][2], [])
            self.assertEqual(rows[1][2], ["r1"])
            self.assertEqual(rows[2][2], ["r2", "r1"])

            row_map = {row[0]: row for row in rows}
            self.assertEqual(row_map["r1"][3], 2)
            self.assertEqual(row_map["r1"][4], ["r2", "r3"])
            self.assertEqual(row_map["r2"][3], 1)
            self.assertEqual(row_map["r2"][4], ["r3"])
            self.assertEqual(row_map["r3"][3], 0)
            self.assertEqual(row_map["r3"][4], [])

            self.assertEqual(row_map["r1"][5], 0)
            self.assertEqual(row_map["r1"][6], [])
            self.assertEqual(row_map["r1"][7], 1)
            self.assertEqual(row_map["r1"][8], ["r2"])
            self.assertEqual(row_map["r2"][5], 1)
            self.assertEqual(row_map["r2"][6], ["r1"])
            self.assertEqual(row_map["r2"][7], 1)
            self.assertEqual(row_map["r2"][8], ["r3"])
            self.assertEqual(row_map["r3"][5], 1)
            self.assertEqual(row_map["r3"][6], ["r2"])
            self.assertEqual(row_map["r3"][7], 0)
            self.assertEqual(row_map["r3"][8], [])

            self.assertEqual(row_map["r1"][9], 3)
            self.assertEqual(row_map["r2"][9], 4)
            self.assertEqual(row_map["r3"][9], 3)

    def test_group_names_flag_toggles_dynamic_truth(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()

            _mk_role(
                roles_dir,
                "r1",
                "r1:\n  enabled: true\n  shared: true\n",
            )
            _mk_role(
                roles_dir,
                "r2",
                (
                    "r2:\n  enabled: true\n  shared: true\n"
                    "r1:\n"
                    "  enabled: \"{{ 'r1' in group_names }}\"\n"
                    "  shared: \"{{ 'r1' in group_names }}\"\n"
                ),
            )

            with_groups = compute_complexity_rows(roles_dir, include_group_names=True)
            without_groups = compute_complexity_rows(
                roles_dir, include_group_names=False
            )

            with_groups_map = {row[0]: row[1] for row in with_groups}
            without_groups_map = {row[0]: row[1] for row in without_groups}

            self.assertEqual(with_groups_map["r2"], 1)
            self.assertEqual(without_groups_map["r2"], 0)
            self.assertEqual(with_groups_map["r1"], 0)
            self.assertEqual(without_groups_map["r1"], 0)

    def test_self_is_not_counted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()

            _mk_role(
                roles_dir,
                "r1",
                "r1:\n  enabled: true\n  shared: true\n",
            )

            rows = compute_complexity_rows(roles_dir)
            row_map = {row[0]: row for row in rows}
            self.assertEqual(row_map["r1"][1], 0)
            self.assertEqual(row_map["r1"][2], [])

    def test_level_caps_recursion_depth(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_chain_roles(roles_dir)

            rows_full = compute_complexity_rows(roles_dir)
            rows_l1 = compute_complexity_rows(roles_dir, max_level=1)
            rows_l2 = compute_complexity_rows(roles_dir, max_level=2)

            full_map = {row[0]: row for row in rows_full}
            l1_map = {row[0]: row for row in rows_l1}
            l2_map = {row[0]: row for row in rows_l2}

            self.assertEqual(full_map["r3"][1], 2)
            self.assertEqual(full_map["r3"][2], ["r2", "r1"])

            self.assertEqual(l1_map["r3"][1], 1)
            self.assertEqual(l1_map["r3"][2], ["r2"])

            self.assertEqual(l2_map["r3"][1], 2)
            self.assertEqual(l2_map["r3"][2], ["r2", "r1"])

            self.assertEqual(l1_map["r2"][2], ["r1"])

            self.assertEqual(full_map["r1"][3], 2)
            self.assertEqual(full_map["r1"][4], ["r2", "r3"])

            self.assertEqual(l1_map["r1"][3], 1)
            self.assertEqual(l1_map["r1"][4], ["r2"])

            self.assertEqual(l2_map["r1"][3], 2)
            self.assertEqual(l2_map["r1"][4], ["r2", "r3"])

    def test_non_application_roles_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()

            non_app_services = roles_dir / "non-app" / ROLE_FILE_META_SERVICES
            non_app_services.parent.mkdir(parents=True)
            non_app_services.write_text(
                "x:\n  enabled: true\n  shared: true\n", encoding="utf-8"
            )

            _mk_role(
                roles_dir,
                "r1",
                "r1:\n  enabled: true\n  shared: true\n",
            )

            rows = compute_complexity_rows(roles_dir)
            names = [row[0] for row in rows]
            self.assertEqual(names, ["r1"])

    def test_format_string_prints_only_role_names(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_chain_roles(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                redirect_stdout(buf),
            ):
                rc = main(["--format", "string", "--sort", "name"])

            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().split(), ["r1", "r2", "r3"])

    def _build_mutual_roles(self, roles_dir: Path) -> None:
        _mk_role(
            roles_dir,
            "r1",
            (
                "r1:\n  enabled: true\n  shared: true\n"
                "r2:\n  enabled: true\n  shared: true\n"
            ),
        )
        _mk_role(
            roles_dir,
            "r2",
            (
                "r2:\n  enabled: true\n  shared: true\n"
                "r1:\n  enabled: true\n  shared: true\n"
            ),
        )
        _mk_role(
            roles_dir,
            "r3",
            "r3:\n  enabled: true\n  shared: true\n",
        )

    def test_base_groups_same_service_cluster(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_mutual_roles(roles_dir)

            rows = compute_complexity_rows(roles_dir)
            row_map = {row.name: row for row in rows}

            self.assertEqual(row_map["r1"].dna, row_map["r2"].dna)
            self.assertNotEqual(row_map["r1"].dna, row_map["r3"].dna)
            self.assertEqual(row_map["r1"].siblings, ["r2"])
            self.assertEqual(row_map["r2"].siblings, ["r1"])
            self.assertEqual(row_map["r3"].siblings, [])

    def test_clone_marks_every_dna_sibling_but_the_heaviest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_mutual_roles(roles_dir)

            row_map = {r.name: r for r in compute_complexity_rows(roles_dir)}
            group = [row_map["r1"], row_map["r2"]]
            original = max(group, key=lambda r: (r.weight, r.name))
            for row in group:
                self.assertEqual(row.clone, row.name != original.name)
            self.assertFalse(row_map["r3"].clone)

    def test_clone_filter_keeps_one_representative_per_dna(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_mutual_roles(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                redirect_stdout(buf),
            ):
                rc = main(
                    [
                        "--format",
                        "string",
                        "--sort",
                        "name",
                        "--filter",
                        "clone == false",
                    ]
                )

            self.assertEqual(rc, 0)
            self.assertEqual(len(buf.getvalue().split()), 2)


if __name__ == "__main__":
    unittest.main()
