# covers: utils/tests/pytest/parsed_yaml.py utils/cache/parsed.py utils/cache/yaml.py
"""A process a test run starts reads the YAML the run has parsed already."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
import unittest
import unittest.mock
from pathlib import Path

from utils.cache import PROJECT_ROOT, ROLES_DIR
from utils.cache.yaml import _reset, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.pytest import parsed_yaml

READER = Path(__file__).with_name("_without_a_parser.py")
SAMPLE = ROLES_DIR / "web-app-nextcloud" / ROLE_FILE_META_SERVICES


class TestParsedYaml(unittest.TestCase):
    def read(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(READER), str(SAMPLE)],
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_child_process_needs_no_parser_for_a_file_of_the_run(self) -> None:
        self.enterContext(unittest.mock.patch.dict(os.environ))
        self.addCleanup(_reset)
        config = types.SimpleNamespace(add_cleanup=self.addCleanup)
        parsed_yaml.pytest_configure(config)
        _reset()
        self.assertNotEqual(0, self.read().returncode)
        parsed = load_yaml_any(SAMPLE)
        child = self.read()
        self.assertEqual(0, child.returncode, child.stderr)
        self.assertEqual(parsed, json.loads(child.stdout))


if __name__ == "__main__":
    unittest.main()
