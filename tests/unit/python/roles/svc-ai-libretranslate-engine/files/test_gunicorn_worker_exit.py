from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-ai-libretranslate-engine"
HOOK = ROLE / "files" / "python" / "gunicorn_worker_exit.py"
CORE = ROLE / "tasks" / "00_core.yml"


class TestImageWiring(unittest.TestCase):
    def test_the_build_context_receives_the_hook(self) -> None:
        staged = [
            task
            for task in load_yaml_any(str(CORE), default_if_missing=[])
            if "stack_host_copy" in task and HOOK.name in task.get("loop", [])
        ]
        self.assertEqual(
            [task["stack_host_copy"]["src"] for task in staged], ["python/{{ item }}"]
        )


if __name__ == "__main__":
    unittest.main()
