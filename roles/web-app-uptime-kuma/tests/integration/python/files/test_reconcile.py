# covers: roles/web-app-uptime-kuma/files/javascript/reconcile.js roles/web-app-uptime-kuma/vars/main.yml
from __future__ import annotations

import json
import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-uptime-kuma"
SCRIPT = ROLE / "files/javascript/reconcile.js"


class TestReconcileAsAProgram(unittest.TestCase):
    def test_it_answers_with_one_marked_line_even_when_the_app_is_not_there(
        self,
    ) -> None:
        prefix = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))[
            "UPTIME_KUMA_RESULT_PREFIX"
        ]
        run = subprocess.run(
            ["node", str(SCRIPT)],
            input="{}",
            capture_output=True,
            text=True,
            check=False,
        )
        (marked,) = [
            line for line in run.stdout.splitlines() if line.startswith(prefix)
        ]
        answer = json.loads(marked.removeprefix(prefix))
        self.assertFalse(answer["ok"])
        self.assertTrue(answer["reason"])
        self.assertEqual(run.returncode, 1)


if __name__ == "__main__":
    unittest.main()
