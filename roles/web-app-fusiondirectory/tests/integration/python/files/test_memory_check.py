import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-fusiondirectory/files/shell/memory_check.sh"
SIZE = "memory_get_usage() > (to_byte(ini_get('memory_limit')) - 2048000)"
VENDOR = f"<?php\nif ({SIZE}) {{\n  warn();\n}}\n"
PATCHED = f"<?php\nif (ini_get('memory_limit') !== '-1' && {SIZE}) {{\n  warn();\n}}\n"


class TestMemoryCheck(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.main = Path(held.name) / "html/main.php"
        self.main.parent.mkdir()
        self.webroot = held.name

    def _start(self, content: str) -> tuple[int, str]:
        self.main.write_text(content, encoding="utf-8")
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={"PATH": os.environ["PATH"], "NGINX_WEBROOT": f"{self.webroot}/"},
            check=False,
        )
        return done.returncode, self.main.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read rewritten by every run

    def test_an_unlimited_php_skips_the_check(self) -> None:
        self.assertEqual(self._start(VENDOR), (0, PATCHED))

    def test_a_restart_leaves_the_patched_file_alone(self) -> None:
        self.assertEqual(self._start(PATCHED), (0, PATCHED))

    def test_a_changed_vendor_file_is_reported(self) -> None:
        code, content = self._start("<?php\nwarn();\n")
        self.assertNotEqual(code, 0)
        self.assertEqual(content, "<?php\nwarn();\n")
