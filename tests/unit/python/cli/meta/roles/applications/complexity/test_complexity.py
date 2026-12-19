# covers: ansible.cfg default.env meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import io
import tempfile
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout
from pathlib import Path

from cli.meta.roles.applications.complexity.cli import (
    _mark_covered,
    main,
    parse_sort_spec,
)
from cli.meta.roles.applications.complexity.model import (
    ComplexityRow,
    compute_variant_complexity_rows,
)
from cli.meta.roles.applications.complexity.reach import Rounds
from cli.meta.roles.applications.complexity.render import (
    _bool_cell,
    _dwidth,
    _header,
    _lifecycle_cell,
)
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)


def _mk_role(
    roles_dir: Path,
    role: str,
    services_yaml: str,
) -> None:
    role_dir = roles_dir / role
    vars_file = role_dir / ROLE_FILE_VARS_MAIN
    services_file = role_dir / ROLE_FILE_META_SERVICES
    vars_file.parent.mkdir(parents=True, exist_ok=True)
    services_file.parent.mkdir(parents=True, exist_ok=True)
    vars_file.write_text(f"application_id: {role}\n", encoding="utf-8")
    services_file.write_text(services_yaml, encoding="utf-8")


def _mk_variants(roles_dir: Path, role: str, variants_yaml: str) -> None:
    path = roles_dir / role / ROLE_FILE_META_VARIANTS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(variants_yaml, encoding="utf-8")


class TestComposeSwarmColumns(unittest.TestCase):
    def _build(self, roles_dir: Path) -> None:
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
        r2_compose = roles_dir / "r2" / ROLE_FILE_TEMPL_COMPOSE
        r2_compose.parent.mkdir(parents=True, exist_ok=True)
        r2_compose.write_text("services: {}\n", encoding="utf-8")
        _mk_variants(
            roles_dir,
            "r2",
            ("- {}\n- services:\n    r1:\n      enabled: false\n      shared: false\n"),
        )

    def test_swarm_runs_every_variant_including_all_off(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"r1", "r2"},
            ):
                r2 = {
                    r.variant: r
                    for r in compute_variant_complexity_rows(roles_dir)
                    if r.name == "r2"
                }
            self.assertTrue(r2[0].swarm)
            self.assertTrue(r2[1].swarm)
            self.assertTrue(r2[0].compose and r2[1].compose)

    def test_integrated_false_when_variant_disables_every_foreign_service(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"r1", "r2"},
            ):
                r2 = {
                    r.variant: r
                    for r in compute_variant_complexity_rows(roles_dir)
                    if r.name == "r2"
                }
            self.assertTrue(r2[0].integrated)
            self.assertFalse(r2[1].integrated)


class TestStackColumn(unittest.TestCase):
    def _build(self, roles_dir: Path) -> None:
        _mk_role(
            roles_dir,
            "stack-app",
            "stack-app:\n  enabled: true\n  shared: true\n",
        )
        compose = roles_dir / "stack-app" / ROLE_FILE_TEMPL_COMPOSE
        compose.parent.mkdir(parents=True, exist_ok=True)
        compose.write_text("services: {}\n", encoding="utf-8")
        _mk_role(
            roles_dir,
            "host-app",
            "host-app:\n  enabled: true\n  shared: true\n",
        )

    def test_symbol_cells_and_headers(self) -> None:
        self.assertEqual(_lifecycle_cell("beta", symbol=True), "🌿")
        self.assertEqual(_lifecycle_cell("eol", symbol=True), "🪦")
        self.assertEqual(_lifecycle_cell("planned", symbol=True), "🧭")
        self.assertEqual(_bool_cell(True, symbol=True), "✅")
        self.assertEqual(_bool_cell(False, symbol=True), "❌")
        self.assertEqual(_header("compose", symbol=True), "🐳")
        self.assertEqual(_bool_cell(True), "true")
        self.assertEqual(_lifecycle_cell("beta"), "beta")
        self.assertEqual(_header("compose", symbol=False), "compose")

    def test_display_width_counts_emoji_as_two(self) -> None:
        """Plain ASCII is 1 cell per char, emoji are 2, and a variation
        selector adds 0 on top of its base emoji."""
        self.assertEqual(_dwidth("ab"), 2)
        self.assertEqual(_dwidth("🐳"), 2)
        self.assertEqual(_dwidth("🛠️"), 2)
        self.assertEqual(_dwidth("✅"), 2)

    def test_all_table_symbols_have_unambiguous_terminal_width(self) -> None:
        """Every table symbol must be a single East-Asian-Wide emoji without a
        variation selector. VS16 sequences on narrow base chars (like the old
        🖥️/➡️/⚖️) render 2 cells in terminals while wcwidth reports 1, which
        shifts every header right of them off its column."""
        import unicodedata

        from cli.meta.roles.applications.complexity.render import (
            _HEADER_SYMBOLS,
            _LIFECYCLE_SYMBOLS,
        )

        symbols = {**_HEADER_SYMBOLS, **_LIFECYCLE_SYMBOLS, "true": "✅", "false": "❌"}
        for name, sym in symbols.items():
            with self.subTest(symbol=name):
                self.assertEqual(
                    unicodedata.east_asian_width(sym[0]),
                    "W",
                    f"{name}={sym!r}: base char is not East-Asian Wide",
                )
                self.assertFalse(
                    any(0xFE00 <= ord(c) <= 0xFE0F for c in sym),
                    f"{name}={sym!r}: contains a variation selector",
                )

    def test_stack_is_per_role_in_variant_mode(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            by_name = {r.name: r for r in compute_variant_complexity_rows(roles_dir)}
            self.assertTrue(by_name["stack-app"].stack)
            self.assertFalse(by_name["host-app"].stack)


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


def _row(
    name: str,
    services: list[str],
    dna: str | None = None,
    variant: int | None = None,
) -> ComplexityRow:
    return ComplexityRow(
        name=name,
        embeds=len(services),
        services=list(services),
        consumers=0,
        consumed_by=[],
        embeds_direct=len(services),
        services_direct=list(services),
        consumers_direct=0,
        consumed_by_direct=[],
        weight=len(services),
        dna=dna or name,
        siblings=[],
        variant=variant,
    )


class TestCoveredBy(unittest.TestCase):
    def test_id_is_numeric_sort_position(self) -> None:
        marked = _mark_covered([_row("A", []), _row("B", [])], planner=_planner())
        self.assertEqual([m.id for m in marked], [1, 2])

    def test_green_rows_get_covered_by_zero(self) -> None:
        marked = _mark_covered([_row("A", ["B"]), _row("C", [])], planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_embedded_row_records_its_embedder_id(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"]),
                _row("B", []),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_superset_of_services_alone_does_not_cover(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["X", "Y"]),
                _row("B", ["X"]),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 0])

    def test_first_green_embedder_wins(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["X"]),
                _row("B", ["X"]),
                _row("X", []),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 0, 2])

    def test_variant_gt0_is_never_covered(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B", "C"]),
                _row("B", [], variant=0),
                _row("C", [], variant=1),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2, 0])

    def test_variant_gt0_covers_a_provider_it_pulls_at_zero(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"], variant=2),
                _row("B", [], variant=0),
            ],
            variant_counts={"B": 1},
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_variant_gt0_does_not_cover_a_provider_with_that_variant(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"], variant=2),
                _row("B", [], variant=0),
            ],
            variant_counts={"B": 5},
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 0])

    def test_variant_zero_covers_whatever_its_provider_count(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"], variant=0),
                _row("B", [], variant=0),
            ],
            variant_counts={"B": 9},
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_a_variant_that_overrides_a_provider_does_not_cover_it(self) -> None:
        rows = [_row("A", ["B", "C"], variant=0), _row("B", []), _row("C", [])]
        marked = _mark_covered(rows, {("A", 0): {"B"}}, planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 0, 1])

    def test_the_override_only_bars_the_provider_it_names(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [])]
        marked = _mark_covered(rows, {("A", 0): {"C"}}, planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_an_override_in_another_variant_leaves_coverage_alone(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [])]
        marked = _mark_covered(rows, {("A", 2): {"B"}}, planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_row_whose_round_never_deploys_the_provider_does_not_cover_it(
        self,
    ) -> None:
        rows = [_row("A", ["B"], variant=3), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 3): {"A": 3}}))
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_row_whose_round_deploys_the_provider_at_zero_covers_it(self) -> None:
        rows = [_row("A", ["B"], variant=3), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 3): {"B": 0, "A": 3}}))
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_round_that_runs_the_provider_in_another_variant_does_not_cover(
        self,
    ) -> None:
        rows = [_row("A", ["B"], variant=3), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 3): {"B": 1, "A": 3}}))
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_the_next_green_row_that_deploys_the_provider_covers_it(self) -> None:
        rows = [
            _row("A", ["B"], variant=3),
            _row("C", ["B"], variant=0),
            _row("B", [], variant=0),
        ]
        marked = _mark_covered(
            rows,
            planner=_planner({("A", 3): {"A": 3}, ("C", 0): {"B": 0, "C": 0}}),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_the_deploy_check_never_widens_what_services_covers(self) -> None:
        rows = [_row("A", [], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 0): {"B": 0, "A": 0}}))
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_row_taking_a_network_its_coverer_never_takes_is_not_covered(
        self,
    ) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"B": 0, "A": 0}},
                networks={("A", 0): CLEARNET_ONLY, ("B", 0): CLEARNET_AND_TOR},
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_coverer_offering_every_network_the_row_takes_covers_it(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"B": 0, "A": 0}},
                networks={("A", 0): CLEARNET_AND_TOR, ("B", 0): CLEARNET_ONLY},
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_row_tested_in_a_mode_its_coverer_is_not_is_not_covered(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(modes={("B", 0): COMPOSE_AND_HOST}),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_coverer_tested_in_every_mode_of_the_row_covers_it(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(modes={("A", 0): COMPOSE_AND_HOST}),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_coverer_running_a_provider_of_the_row_in_another_variant_does_not_cover(
        self,
    ) -> None:
        rows = [_row("A", ["B", "C"], variant=0), _row("B", ["C"], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"A": 0, "B": 0, "C": 0}, ("B", 0): {"B": 0, "C": 1}}
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_coverer_running_the_row_providers_as_its_round_does_covers_it(
        self,
    ) -> None:
        rows = [_row("A", ["B", "C"], variant=0), _row("B", ["C"], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"A": 0, "B": 0, "C": 1}, ("B", 0): {"B": 0, "C": 1}}
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 1])


CLEARNET_ONLY = frozenset({"clearnet"})
CLEARNET_AND_TOR = frozenset({"clearnet", "tor"})
COMPOSE_ONLY = frozenset({"compose"})
COMPOSE_AND_HOST = frozenset({"compose", "host"})


def _planner(
    runs: dict[tuple[str, int], dict[str, int]] | None = None,
    *,
    networks: dict[tuple[str, int], frozenset[str]] | None = None,
    modes: dict[tuple[str, int], frozenset[str]] | None = None,
) -> Rounds:
    """A ``planner`` stub answering from fixed tables.

    Args:
        runs: ``{(role, variant): {role: variant}}`` per coverer; a row absent
            from it runs every role of its ``services`` in variant 0.
        networks: ``{(role, variant): network modes}``; a row absent from it
            takes clearnet only.
        modes: ``{(role, variant): deploy modes}``; a row absent from it is
            tested in compose only.

    Returns:
        :class:`Rounds` answering from those tables.
    """

    def key(row: ComplexityRow) -> tuple[str, int]:
        return (row.name, row.variant or 0)

    return Rounds(
        lambda row: (modes or {}).get(key(row), COMPOSE_ONLY),
        lambda row: (networks or {}).get(key(row), CLEARNET_ONLY),
        lambda row: (runs or {}).get(
            key(row), {**dict.fromkeys(row.services, 0), row.name: row.variant or 0}
        ),
    )


if __name__ == "__main__":
    unittest.main()
