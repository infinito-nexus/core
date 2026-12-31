# covers: roles/web-app-wordpress/files/shell/move_network.sh
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-wordpress/files/shell/move_network.sh"
WP = Path(__file__).parent / "fixtures" / "wp.sh"
OLD = "old.example.org"
BASE = "https://new.example.org"


class TestMoveNetwork(unittest.TestCase):
    def _move(self, refuses: str) -> tuple[int, list[tuple[str, str]], set[str]]:
        """
        Args:
            refuses: the text wp fails to replace, empty for none.

        Returns:
            The exit code, every replacement as (from, to), and the sites wp
            was told to load.
        """
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "wp").symlink_to(WP)
            log = root / "log"
            done = subprocess.run(
                ["sh", str(SCRIPT), OLD, BASE, "/var/www/html"],
                env={
                    "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                    "STUB_LOG": str(log),
                    "STUB_REFUSES": refuses,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = [
                line.split("\x1f")
                for line in log.read_text().splitlines()  # nocheck: cache-read tempdir
            ]
        sites = {word for call in calls for word in call if word.startswith("--url=")}
        return done.returncode, [(call[1], call[2]) for call in calls], sites

    def test_every_form_of_the_old_address_becomes_the_new_one(self) -> None:
        code, replaced, sites = self._move(refuses="")
        self.assertEqual(code, 0)
        text = f"http://{OLD}/a https://{OLD}/b //{OLD}/c {OLD}"
        for old, new in replaced:
            text = text.replace(old, new)
        host = BASE.partition("://")[2]
        self.assertEqual(text, f"{BASE}/a {BASE}/b //{host}/c {host}")
        self.assertEqual(sites, {f"--url={OLD}"})

    def test_the_domain_of_the_network_stays_while_an_address_fails(self) -> None:
        code, replaced, _ = self._move(refuses=f"https://{OLD}")
        self.assertNotEqual(code, 0)
        self.assertNotIn(OLD, [old for old, _ in replaced])


if __name__ == "__main__":
    unittest.main()
