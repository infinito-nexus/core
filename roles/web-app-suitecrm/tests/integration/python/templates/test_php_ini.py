from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import ChainableUndefined, Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

TEMPLATE = PROJECT_ROOT / "roles/web-app-suitecrm/templates/php.ini.j2"
FAILING_SIGN_IN = Path(__file__).parent / "fixtures/failing_sign_in.php"
PHP = shutil.which("php")


@unittest.skipUnless(PHP, "php is not installed")
class TestPhpIni(unittest.TestCase):
    def test_an_uncaught_error_keeps_the_password_out_of_the_log(self) -> None:
        environment = Environment(
            undefined=ChainableUndefined, autoescape=select_autoescape()
        )
        environment.globals["lookup"] = lambda *args, **kwargs: ""
        ini = Path(self.enterContext(tempfile.TemporaryDirectory())) / "php.ini"
        ini.write_text(environment.from_string(read_text(str(TEMPLATE))).render())

        failed = subprocess.run(
            [PHP, "-c", str(ini), str(FAILING_SIGN_IN)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

        output = failed.stdout + failed.stderr
        self.assertIn("Uncaught Exception: no database", output)
        self.assertIn("login()", output)
        self.assertNotIn("made-up", output)


if __name__ == "__main__":
    unittest.main()
