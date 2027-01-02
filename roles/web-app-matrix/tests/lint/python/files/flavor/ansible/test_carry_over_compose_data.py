from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
TASK = ROLE / "tasks" / "flavor" / "ansible" / "01_carry_over_compose_data.yml"


class TestTheCarryOverRunsBeforeMdadStarts(unittest.TestCase):
    def test_it_precedes_every_step_that_can_start_the_mdad_playbook(self) -> None:
        steps = [
            task["include_tasks"]
            for task in load_yaml_any(
                str(ROLE / "tasks" / "flavor" / "ansible" / "main.yml"),
                default_if_missing=[],
            )
        ]

        position = steps.index(TASK.name)
        for starter in ("03_render_inventory.yml", "05_run_playbook.yml"):
            with self.subTest(starter=starter):
                self.assertLess(position, steps.index(starter))


if __name__ == "__main__":
    unittest.main()
