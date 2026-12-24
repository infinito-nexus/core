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
    compute_variant_complexity_rows,
)
from cli.meta.roles.applications.complexity.render import (
    _bool_cell,
    _dwidth,
    _header,
    _lifecycle_cell,
)
from utils.roles.mapping import (
    ROLE_FILE_META_TESTS,
    ROLE_FILE_TEMPL_COMPOSE,
)

from ._helpers import _mk_role, _mk_variants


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

    def test_tested_role_is_compose_and_swarm(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"r1", "r2"},
            ):
                rows = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertTrue(rows["r2"].compose)
            self.assertTrue(rows["r2"].swarm)

    def test_untested_role_is_neither(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value=set(),
            ):
                rows = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertFalse(rows["r2"].compose)
            self.assertFalse(rows["r2"].swarm)

    def test_only_a_role_that_declares_kubernetes_is_deployed_there(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)
            _mk_role(
                roles_dir,
                "r3",
                "r3:\n  enabled: true\n  modes:\n    kubernetes:\n      enabled: true\n",
            )

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"r2", "r3"},
            ):
                for compute in (
                    compute_complexity_rows,
                    compute_variant_complexity_rows,
                ):
                    with self.subTest(compute=compute.__name__):
                        rows = {r.name: r for r in compute(roles_dir)}
                        self.assertFalse(rows["r2"].test_kubernetes)
                        self.assertTrue(rows["r3"].test_kubernetes)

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

    def test_stack_is_true_only_for_image_bearing_roles(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            by_name = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertTrue(by_name["stack-app"].stack)
            self.assertFalse(by_name["host-app"].stack)

    def test_host_column_gates_on_non_stack_and_modes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)
            _mk_role(
                roles_dir,
                "host-off",
                "host-off:\n  enabled: true\n  modes:\n    host:\n      enabled: false\n",
            )

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"host-app", "host-off", "stack-app"},
            ):
                by_name = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertTrue(by_name["host-app"].host)  # non-stack, default enabled
            self.assertFalse(by_name["stack-app"].host)  # stack roles are never host
            self.assertFalse(by_name["host-off"].host)  # modes.host.enabled: false

    def test_tests_yml_skip_clears_test_columns_but_not_base(self) -> None:
        """meta/tests.yml skip deactivates testing a mode (test_* columns)
        while the base capability columns stay untouched."""
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)
            (roles_dir / "host-app" / ROLE_FILE_META_TESTS).write_text(
                "---\nskip:\n  - host\n", encoding="utf-8"
            )

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"host-app", "stack-app"},
            ):
                by_name = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertTrue(by_name["host-app"].host)
            self.assertFalse(by_name["host-app"].test_host)
            self.assertTrue(by_name["stack-app"].test_compose)
            self.assertTrue(by_name["stack-app"].compose)

    def test_host_column_gates_on_lifecycle_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value=set(),
            ):
                by_name = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertFalse(by_name["host-app"].host)  # outside lifecycle envelope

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

    def test_filter_by_stack(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                redirect_stdout(buf),
            ):
                rc = main(["--format", "string", "--filter", "stack == true"])

            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().split(), ["stack-app"])

    def test_swarm_is_false_when_stack_is_false(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build(roles_dir)

            with mock.patch(
                "cli.meta.roles.applications.complexity.model._tested_apps",
                return_value={"stack-app", "host-app"},
            ):
                whole = {r.name: r for r in compute_complexity_rows(roles_dir)}
                per_variant = {
                    r.name: r for r in compute_variant_complexity_rows(roles_dir)
                }
            self.assertFalse(whole["host-app"].stack)
            self.assertFalse(whole["host-app"].swarm)
            self.assertFalse(per_variant["host-app"].swarm)


class TestLifecycleFilter(unittest.TestCase):
    def _build_lifecycle_roles(self, roles_dir: Path) -> None:
        _mk_role(
            roles_dir,
            "alpha-app",
            "alpha-app:\n  enabled: true\n  shared: true\n  lifecycle: alpha\n",
        )
        _mk_role(
            roles_dir,
            "beta-app",
            "beta-app:\n  enabled: true\n  shared: true\n  lifecycle: beta\n",
        )

    def test_lifecycle_is_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_lifecycle_roles(roles_dir)

            by_name = {r.name: r for r in compute_complexity_rows(roles_dir)}
            self.assertEqual(by_name["alpha-app"].lifecycle, "alpha")
            self.assertEqual(by_name["beta-app"].lifecycle, "beta")

    def test_filter_by_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            roles_dir = Path(td) / "roles"
            roles_dir.mkdir()
            self._build_lifecycle_roles(roles_dir)

            buf = io.StringIO()
            with (
                mock.patch(
                    "cli.meta.roles.applications.complexity.cli.PROJECT_ROOT",
                    Path(td),
                ),
                redirect_stdout(buf),
            ):
                rc = main(["--format", "string", "--filter", "lifecycle == alpha"])

            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().split(), ["alpha-app"])


if __name__ == "__main__":
    unittest.main()
