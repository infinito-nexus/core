from __future__ import annotations

import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "web-svc-logout"
SCRIPT = ROLE / "files" / "shell" / "backchannel_failures.sh"
TASKS = ROLE / "tasks" / "utils" / "playwright_post_pass.yml"


class TestPlaywrightPostPass(unittest.TestCase):
    def test_the_task_passes_every_variable_the_collector_requires(self):
        required = set(re.findall(r': "\$\{(\w+):\?', read_text(str(SCRIPT))))
        collect = load_yaml_any(str(TASKS))[0]["block"][0]
        self.assertEqual(set(collect["environment"]), required)


if __name__ == "__main__":
    unittest.main()
