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
    parse_sort_spec,
)
from cli.meta.roles.applications.complexity.model import (
    compute_complexity_rows,
    compute_variant_complexity_rows,
)
from utils.cache.yaml import load_yaml_str

from ._helpers import _mk_role, _mk_variants, _planner


class TestParseSortSpec(unittest.TestCase):
    def test_single_column_defaults_to_ascending(self) -> None:
        self.assertEqual(parse_sort_spec("embeds"), [("embeds", False)])

    def test_direction_before_or_after_column(self) -> None:
        self.assertEqual(parse_sort_spec("desc embeds"), [("embeds", True)])
        self.assertEqual(parse_sort_spec("embeds desc"), [("embeds", True)])

    def test_multiple_clauses_keep_order(self) -> None:
        self.assertEqual(
            parse_sort_spec("desc embeds, asc weight"),
            [("embeds", True), ("weight", False)],
        )

    def test_unknown_token_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_sort_spec("desc bogus")

    def test_clause_without_column_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_sort_spec("desc")


class TestMultiKeySort(unittest.TestCase):
    def _build_tie_roles(self, roles_dir: Path) -> None:
        for name in ("a", "b", "c"):
            _mk_role(
                roles_dir,
                name,
                f"{name}:\n  enabled: true\n  shared: true\n",
            )

    def test_later_column_breaks_ties_of_earlier(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_tie_roles(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                redirect_stdout(buf),
            ):
                rc = main(["--format", "string", "--sort", "desc embeds, desc name"])

            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().split(), ["c", "b", "a"])


class TestSortByCoveredBy(unittest.TestCase):
    def _build_cover_chain(self, roles_dir: Path) -> None:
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

    def test_covered_by_is_accepted_as_a_sort_key(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_cover_chain(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                # Limitation: the deploy planner resolves includes against the
                # project's own roles/, so it cannot plan this fixture tree.
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.rounds",
                    lambda _roles_dir: _planner(),
                ),
                redirect_stdout(buf),
            ):
                rc = main(
                    ["--format", "string", "--sort", "desc embeds, asc covered_by"]
                )

            self.assertEqual(rc, 0)


class TestVariantMode(unittest.TestCase):
    def _build_variant_roles(self, roles_dir: Path) -> None:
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
        _mk_variants(
            roles_dir,
            "r2",
            ("- {}\n- services:\n    r1:\n      enabled: false\n      shared: false\n"),
        )

    def _build_many_variant_role(
        self, roles_dir: Path, name: str, *, variants: int
    ) -> None:
        _mk_role(
            roles_dir,
            name,
            f"{name}:\n  enabled: true\n  shared: true\n",
        )
        _mk_variants(roles_dir, name, "- {}\n" * variants)

    def test_variant_recomputes_embeds_per_variant(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_variant_roles(roles_dir)

            rows = compute_variant_complexity_rows(roles_dir)
            r2 = {row.variant: row for row in rows if row.name == "r2"}

            self.assertEqual(set(r2), {0, 1})
            self.assertEqual(r2[0].embeds, 1)
            self.assertEqual(r2[1].embeds, 0)

    def test_variants_count_per_role(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_variant_roles(roles_dir)

            whole_role_rows = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertEqual(whole_role_rows["r2"].variants, 2)
            self.assertEqual(whole_role_rows["r1"].variants, 1)

            variant_rows = compute_variant_complexity_rows(roles_dir)
            self.assertTrue(all(r.variants == 1 for r in variant_rows))

    def test_whole_role_counts_every_declared_variant(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_many_variant_role(roles_dir, "big", variants=4)

            whole_role = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertEqual(whole_role["big"].variants, 4)

    def test_every_variant_gets_its_own_row(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_many_variant_role(roles_dir, "big", variants=4)

            variant_rows = compute_variant_complexity_rows(roles_dir)
            self.assertTrue(all(r.variants == 1 for r in variant_rows))
            self.assertEqual(len([r for r in variant_rows if r.name == "big"]), 4)

    def test_variant_string_output_suffixes_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_variant_roles(roles_dir)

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
                        "--variant",
                        "--format",
                        "string",
                        "--sort",
                        "asc name, asc variant",
                    ]
                )

            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().split(), ["r1#0", "r2#0", "r2#1"])

    def test_yaml_format_carries_variant_and_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_variant_roles(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                redirect_stdout(buf),
            ):
                rc = main(["--variant", "--format", "yaml"])

            self.assertEqual(rc, 0)
            data = load_yaml_str(buf.getvalue())
            self.assertTrue(
                all(
                    "id" in row and "variant" in row and "covered_by" in row
                    for row in data
                )
            )
            self.assertTrue(all(isinstance(row["id"], int) for row in data))
            self.assertEqual(
                sorted(row["id"] for row in data), list(range(1, len(data) + 1))
            )
            self.assertEqual(
                [row["row"] for row in data], list(range(1, len(data) + 1))
            )


if __name__ == "__main__":
    unittest.main()
