from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

ROLES = PROJECT_ROOT / "roles"


class TestMatomo(unittest.TestCase):
    ROLE = "web-app-matomo"
    TASKS = "tasks/03_install_path.yml"
    NAME = "MATOMO_TWO_FACTOR_MODE"

    def _task(self) -> dict:
        tasks = load_yaml_str(read_text(str(ROLES / self.ROLE / self.TASKS)))
        return next(
            task
            for task in tasks
            if isinstance(task.get("environment"), dict)
            and self.NAME in task["environment"]
        )

    def test_the_requirement_converges_on_every_deploy_after_the_plugin_switch(
        self,
    ) -> None:
        tasks = load_yaml_str(read_text(str(ROLES / self.ROLE / self.TASKS)))
        task = self._task()
        switch = next(
            t for t in tasks if t.get("register") == "matomo_two_factor_plugin"
        )
        self.assertLess(tasks.index(switch), tasks.index(task))


if __name__ == "__main__":
    unittest.main()
