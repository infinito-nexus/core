import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/dsk-gnt-claude"
SCRIPT = ROLE_DIR / "files/shell/claude-gateway.sh"
ENV_PATH = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))["agnt_claude_env_path"]
SOURCED = re.compile(r"^\s*(?:source|\.)\s+(\S+)\s*$", re.MULTILINE)


class TestClaudeGateway(unittest.TestCase):
    def test_the_launcher_sources_exactly_the_role_env_path(self):
        self.assertEqual(SOURCED.findall(read_text(str(SCRIPT))), [ENV_PATH])


if __name__ == "__main__":
    unittest.main()
