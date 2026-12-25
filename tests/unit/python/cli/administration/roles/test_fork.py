# covers: cli/administration/roles/fork.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.administration.roles.fork import core_release, core_warning, kept_warning
from cli.administration.roles.marker import MARKER_FILE, marker_text

from ._fixtures import write

ROLE = "web-app-demo"
FORK = "https://example.invalid/walle/i8-role-demo.git roles/web-app-demo @ v1.1.0"
PIN = "https://example.invalid/acme/i8-role-demo.git roles/web-app-demo @ v1.0.0"


class TestCoreRelease(unittest.TestCase):
    def test_the_release_is_read_without_its_prefix(self):
        for version in ("v17.0.0", "17.0.0"):
            with self.subTest(version=version):
                self.assertEqual(
                    "17.0.0", core_release(f"core:\n  version: {version}\n")
                )

    def test_a_text_that_names_no_release_reads_as_none(self):
        for text in (
            None,
            "",
            "- core\n",
            "core: [\n",
            "core: v17.0.0\n",
            "core: {}\n",
            "core:\n  version: 17\n",
            "core:\n  version: main\n",
            "core:\n  version: !custom v17.0.0\n",
            "core: {}\n---\ncore: {}\n",
            "core:\n  version: !!bool maybe\n",
            "core:\n  version: !!int ''\n",
            "core:\n  version: !!timestamp x\n",
            "core:\n  version: !!timestamp {=: x}\n",
        ):
            with self.subTest(text=text):
                self.assertEqual("", core_release(text))


class TestCoreWarning(unittest.TestCase):
    def test_a_fork_made_for_the_running_core_is_silent(self):
        self.assertIsNone(core_warning(ROLE, "17.0.0", "17.0.0"))

    def test_a_fork_made_for_another_core_names_the_role_and_both_releases(self):
        self.assertEqual(
            f"[WARN] {ROLE}: the fork was made for core 16.2.0 (infinito.yml), but "
            "core 17.0.0 runs; test it before you rely on it",
            core_warning(ROLE, "16.2.0", "17.0.0"),
        )

    def test_a_fork_that_names_no_core_says_so(self):
        self.assertEqual(
            f"[WARN] {ROLE}: the fork names no core release in infinito.yml, so "
            "nothing tells whether it fits core 17.0.0",
            core_warning(ROLE, "", "17.0.0"),
        )


class TestKeptWarning(unittest.TestCase):
    def test_it_names_the_fork_the_pin_and_the_way_back(self):
        for bundled, back in (
            (True, "make roles-clean, then make roles-pull, places the official role"),
            (False, "To go back, delete its fork entry and pull with the inventory"),
        ):
            with self.subTest(bundled=bundled), tempfile.TemporaryDirectory() as tmp:
                role = Path(tmp) / ROLE
                write(role / MARKER_FILE, marker_text(ROLE, ROLE, FORK, "", "", PIN))
                warning = kept_warning(role, bundled)
                self.assertTrue(warning.startswith(f"[WARN] {ROLE}: "), warning)
                self.assertIn(f"fork {FORK} instead of {PIN}", warning)
                self.assertIn(back, warning)


if __name__ == "__main__":
    unittest.main()
