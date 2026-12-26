# covers: roles/web-app-friendica/files/shell/seed_picture_limit.sh

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-friendica/files/shell/seed_picture_limit.sh"
SHIPPED = "800000"
DECLARED = "3145728"

PHP = """#!/bin/sh
cat ships
"""

CONSOLE = f"""#!{sys.executable}
import pathlib
import sys

command, category, key, *value = sys.argv[1:]
if command != "config":
    sys.exit("not a config command")
name = category + "." + key
stored = pathlib.Path("stored")
if not value:
    print(name + " => " + stored.read_text())
elif stored.read_text() == value[0]:
    sys.exit(name + " already set to " + value[0] + ".")
elif pathlib.Path("refuses").exists():
    print("Unable to set " + name)
else:
    stored.write_text(value[0])
    print(name + " <= " + value[0])
"""


class TestSeedPictureLimit(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name)
        for path, text in (("php", PHP), ("bin/console", CONSOLE)):
            stand_in = self.app / path
            stand_in.parent.mkdir(exist_ok=True)
            stand_in.write_text(text)
            stand_in.chmod(0o755)
        (self.app / "ships").write_text(SHIPPED)
        (self.app / "stored").write_text(SHIPPED)

    def _seed(self, limit: str) -> tuple[bool, str]:
        result = subprocess.run(
            ["sh", str(SCRIPT), limit],
            cwd=self.app,
            env={**os.environ, "PATH": f"{self.app}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0, result.stdout

    def test_the_shipped_limit_is_replaced_once(self) -> None:
        self.assertEqual(
            self._seed(DECLARED), (True, f"system.maximagesize <= {DECLARED}\n")
        )
        self.assertEqual(self._seed(DECLARED), (True, ""))

    def test_the_limit_an_admin_chose_stays(self) -> None:
        (self.app / "stored").write_text("20m")
        self.assertEqual(self._seed(DECLARED), (True, ""))

    def test_the_shipped_limit_stays_when_it_is_the_declared_one(self) -> None:
        self.assertEqual(self._seed(SHIPPED), (True, ""))

    def test_a_limit_friendica_cannot_store_is_an_error(self) -> None:
        (self.app / "refuses").touch()
        self.assertEqual(
            self._seed(DECLARED), (False, "Unable to set system.maximagesize\n")
        )

    def test_a_friendica_that_ships_no_limit_is_an_error(self) -> None:
        (self.app / "ships").write_text("")
        self.assertEqual(self._seed(DECLARED), (False, ""))


if __name__ == "__main__":
    unittest.main()
