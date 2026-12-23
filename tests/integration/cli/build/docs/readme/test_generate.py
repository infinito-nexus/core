from __future__ import annotations

import importlib
import re
import subprocess
import unittest

from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

_unit = importlib.import_module("tests.unit.python.cli.build.docs.readme.test_generate")

MARKED_SECRET = _unit.MARKED_SECRET
READS_COUNTRY = _unit.READS_COUNTRY
_production_block = _unit._production_block


class TestServiceProviderCountry(unittest.TestCase):
    def test_the_production_commands_parse_as_bash(self) -> None:
        for files in (
            {ROLE_FILE_TEMPL_COMPOSE: "", ROLE_FILE_VARS_MAIN: READS_COUNTRY},
            {ROLE_FILE_VARS_MAIN: READS_COUNTRY},
            {ROLE_FILE_TEMPL_COMPOSE: "", ROLE_FILE_META_SECRETS: MARKED_SECRET},
            {ROLE_FILE_META_SECRETS: MARKED_SECRET},
        ):
            block = _production_block(files)
            scripts = re.findall(r"```bash\n(.*?)```", block, re.DOTALL)
            self.assertTrue(scripts)
            for script in scripts:
                checked = subprocess.run(
                    ["bash", "-n"],
                    input=script,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(checked.returncode, 0, checked.stderr)


if __name__ == "__main__":
    unittest.main()
