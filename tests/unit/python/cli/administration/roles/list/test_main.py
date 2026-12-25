# covers: cli/administration/roles/list/__main__.py cli/administration/roles/marker.py
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import cli.administration.roles.list.__main__ as list_main
from cli.administration.roles.marker import MARKER_FILE, marker_text

ORIGIN = "https://example.invalid/w.git ansible/roles/web-app-cst-a @ v1 (commit abc)"
PIN = "https://example.invalid/o.git roles/web-app-b @ v0 (commit def)"


class TestListMain(unittest.TestCase):
    def list_roles(self, replaces: dict[str, str]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            roles = Path(tmp)
            for name, pin in replaces.items():
                marker = roles / name / MARKER_FILE
                marker.parent.mkdir()
                marker.write_text(
                    marker_text(name, name, ORIGIN, "1.0.0", "", pin),
                    encoding="utf-8",
                )
            (roles / "web-app-cst-hand").mkdir()
            (roles / "web-app-nextcloud").mkdir()
            with (
                unittest.mock.patch.object(list_main, "ROLES_DIR", roles),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(0, list_main.main([]))
        return out.getvalue().splitlines()

    def test_a_column_names_the_pin_a_fork_replaces_and_a_dash_for_no_fork(self):
        header, fork, plain = self.list_roles({"web-app-b": PIN, "web-app-cst-a": ""})
        source, fork_of = header.index("SOURCE"), header.index("FORK OF")
        self.assertEqual(
            ("web-app-cst-a", ORIGIN, "-"),
            (
                plain[:source].strip(),
                plain[source:fork_of].strip(),
                plain[fork_of:],
            ),
        )
        self.assertEqual(
            ("web-app-b", ORIGIN, PIN),
            (fork[:source].strip(), fork[source:fork_of].strip(), fork[fork_of:]),
        )

    def test_a_checkout_without_a_placed_role_prints_nothing(self):
        self.assertEqual([], self.list_roles({}))

    def test_paths_lists_every_external_role_directory_git_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = Path(tmp) / "roles"
            for name in ("web-app-notes", "web-app-cst-a"):
                marker = roles / name / MARKER_FILE
                marker.parent.mkdir(parents=True)
                marker.write_text(
                    marker_text(name, name, ORIGIN, "1.0.0", "", ""), encoding="utf-8"
                )
            (roles / "web-app-cst-hand").mkdir()
            (roles / "web-app-nextcloud").mkdir()
            (roles / "web-app-cst-file").write_text("x", encoding="utf-8")
            (roles / "web-app-cst-link").symlink_to(roles / "web-app-nextcloud")
            with (
                unittest.mock.patch.object(list_main, "ROLES_DIR", roles),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(0, list_main.main(["--paths"]))
        self.assertEqual(
            ["roles/web-app-cst-a", "roles/web-app-cst-hand", "roles/web-app-notes"],
            out.getvalue().splitlines(),
        )


if __name__ == "__main__":
    unittest.main()
