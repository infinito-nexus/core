from __future__ import annotations

import importlib
import shutil
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from .test_spec_secrets_capture import CONFIG, node

_unit = importlib.import_module(
    "tests.unit.python.roles.test-e2e-playwright.test_retry_failed_only"
)
NARROW_FILE = _unit.NARROW_FILE
SLURP = _unit.SLURP
environment = _unit.environment
mount = _unit.mount
pass_scope = _unit.pass_scope
role_task = _unit.role_task

FIXTURES = Path(__file__).parent / "fixtures"
NETWORK = CONFIG.parent / "personas" / "utils" / "network.js"


def record_file() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        stub = Path(tmp) / "node_modules" / "@playwright" / "test"
        stub.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "playwright_test_stub.js", stub / "index.js")
        utils = Path(tmp) / "tests" / "personas" / "utils"
        utils.mkdir(parents=True)
        shutil.copyfile(NETWORK, utils / NETWORK.name)
        config = Path(tmp) / CONFIG.name
        config.write_text(read_text(str(CONFIG)))
        timeouts = {
            f"PLAYWRIGHT_{name}_TIMEOUT": "1"
            for name in ("TEST", "EXPECT", "NAVIGATION", "ACTION")
        }
        return node(
            read_text(str(FIXTURES / "show_record_file.js")), str(config), **timeouts
        )


class TestRetryRerunsOnlyTheUnfinishedTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_config_writes_the_record_where_the_retry_reads_it(self) -> None:
        host, container = mount("/reports")
        written = record_file()
        slurp = role_task(NARROW_FILE, "📖 Read the tests")
        read = environment().from_string(slurp[SLURP]["src"]).render(**pass_scope(None))
        self.assertEqual(written.replace(container, host, 1), read)


if __name__ == "__main__":
    unittest.main()
