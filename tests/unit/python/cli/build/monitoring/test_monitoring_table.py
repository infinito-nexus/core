# covers: cli/build/docs/markers.py cli/build/monitoring/** meta/categories.yml tests/unit/python/utils/roles/applications/wazuh/__init__.py utils/roles/applications/wazuh/monitoring.py
from __future__ import annotations

import contextlib
import io
import unittest

from cli.build.monitoring import BEGIN, END, render, update
from cli.build.monitoring.__main__ import main
from tests.unit.python.utils.roles.applications.wazuh import MadeUpRoles
from utils.roles.custom import MARKER_FILE, MARKER_HEADER

PAGE = f"# Title\n\nintro\n\n{BEGIN}\nstale\n{END}\n\nafter\n"


class TestTable(MadeUpRoles, unittest.TestCase):
    def rows(self) -> dict[str, list[str]]:
        cells = [
            [cell.strip() for cell in line.strip("|").split("|")]
            for line in render(self.roles_dir).splitlines()[2:]
        ]
        return {row[0]: row[1:] for row in cells}

    def test_a_row_shows_tier_log_and_probes(self) -> None:
        self.app("web-app-demo")
        tier, log, probes = self.rows()["`web-app-demo`"]
        self.assertEqual(("`2`", "`stdout`"), (tier, log))
        self.assertEqual(
            [
                "attack request",
                "wrong password",
                "shell in the container",
                "known vulnerability",
            ],
            probes.split(", "),
        )

    def test_a_role_with_flavors_shows_the_source_of_each(self) -> None:
        self.role(
            "svc-storage-demo",
            {
                "tier": 0,
                "log": {"a": "unit:a.service", "b": "unit:b.service"},
                "profile": "full",
                "login_probe": False,
            },
            entry={"flavor": "b"},
        )
        self.assertEqual(
            "`unit:a.service` (a), `unit:b.service` (b)",
            self.rows()["`svc-storage-demo`"][1],
        )

    def test_an_open_role_shows_as_open_and_a_bare_one_without_probes(self) -> None:
        self.role("svc-opt-demo")
        self.assertEqual({"`svc-opt-demo`": ["open", "open", "none"]}, self.rows())

    def test_a_pulled_role_is_left_out(self) -> None:
        self.app("web-app-cst-shop")
        self.app("web-app-guest")
        self.write(
            f"roles/web-app-guest/{MARKER_FILE}",
            f"{MARKER_HEADER}\ndirectory: web-app-guest\n",
        )
        self.assertEqual({}, self.rows())

    def test_a_linked_role_is_left_out(self) -> None:
        self.app("sys-svc-elsewhere")
        (self.roles_dir / "web-app-linked").symlink_to(
            self.roles_dir / "sys-svc-elsewhere"
        )
        self.assertEqual({}, self.rows())

    def test_a_contract_that_cannot_be_read_stops_the_table(self) -> None:
        self.app("web-app-demo", tier=7)
        with self.assertRaisesRegex(
            ValueError, "web-app-demo: demo.monitoring: tier must be"
        ):
            render(self.roles_dir)

    def test_only_the_table_of_the_page_changes(self) -> None:
        self.app("web-app-demo")
        page = update(PAGE, self.roles_dir)
        self.assertNotIn("stale", page)
        self.assertTrue(page.startswith("# Title\n\nintro\n\n"))
        self.assertTrue(page.endswith("\nafter\n"))
        self.assertEqual(page, update(page, self.roles_dir))


class TestMain(MadeUpRoles, unittest.TestCase):
    def run_main(self) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        self.write("page.md", PAGE)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(
                [
                    "--doc",
                    str(self.root / "page.md"),
                    "--roles-dir",
                    str(self.roles_dir),
                ]
            )
        page = (self.root / "page.md").read_text("utf-8")  # nocheck: cache-read
        return code, page, err.getvalue()

    def test_the_page_is_written(self) -> None:
        self.app("web-app-demo")
        self.assertEqual((0, update(PAGE, self.roles_dir), ""), self.run_main())

    def test_a_broken_contract_is_named_and_the_page_stays(self) -> None:
        self.app("web-app-demo", log="journald")
        code, page, message = self.run_main()
        self.assertEqual((1, PAGE), (code, page))
        self.assertIn("web-app-demo: demo.monitoring: log must be", message)


if __name__ == "__main__":
    unittest.main()
