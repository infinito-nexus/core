from __future__ import annotations

import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path

stages = importlib.import_module(
    "roles.web-app-nextcloud.tests.unit.python.test_plugin_stages"
)


class TestPinnedInstall(unittest.TestCase):
    def test_php_receives_the_whole_script(self):
        shell = stages.install_shell("3.0.0", "")
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("OCC", "EXEC"):
                stub = Path(tmp, name)
                stub.write_text("#!/bin/sh\nexec cat\n")
                stub.chmod(0o755)
            result = subprocess.run(
                [shell["executable"], "-c", shell["cmd"]],
                input=shell["stdin"],
                env={"PATH": f"{tmp}:/usr/bin:/bin"},
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        self.assertEqual(result.stdout, shell["stdin"])


if __name__ == "__main__":
    unittest.main()
