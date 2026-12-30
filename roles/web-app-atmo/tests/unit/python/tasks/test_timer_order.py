from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "web-app-atmo" / "tasks"


def _render(expression: str, variables: dict) -> object:
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(trust_as_template(expression))


class TestTimerOrder(unittest.TestCase):
    def test_the_old_timer_stops_before_the_new_one_starts(self) -> None:
        (change,) = load_yaml_any(TASKS / "01_syncs.yml")
        for in_nodered, order in (
            (True, ["sidecar", "engine"]),
            (False, ["engine", "sidecar"]),
        ):
            with self.subTest(in_nodered=in_nodered):
                sides = _render(change["loop"], {"ATMO_TIMER_IN_NODERED": in_nodered})
                self.assertEqual(sides, order)

    def test_the_engine_gives_the_timer_up_when_it_is_not_active(self) -> None:
        (withdrawal,) = (
            task
            for task in load_yaml_any(TASKS / "utils" / "timer" / "engine.yml")
            if task.get("vars")
            == {"application_id": "web-app-nodered", "nodered_sync_install": {}}
        )
        condition = f"{{{{ {withdrawal['when']} }}}}"
        for active, withdrawn in ((["atmo-timer"], False), ([], True)):
            with self.subTest(active=active):
                result = _render(condition, {"nodered_sync_ids": active})
                self.assertIs(result, withdrawn)


if __name__ == "__main__":
    unittest.main()
