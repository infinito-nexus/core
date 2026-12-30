# covers: tasks/stages/02_server.yml group_vars/all/00_general.yml
from __future__ import annotations

import unittest
import unittest.mock

import jinja2
from ansible.plugins.filter.core import FilterModule as CoreFilters

from cli.administration.deploy.dedicated.switches import switched_off
from utils.cache.yaml import load_yaml_any
from utils.github.variant.parts import ALL_PARTS, FIRST, SECOND, THIRD
from utils.tests.swarm import deploy

from . import PROJECT_ROOT

STAGE = PROJECT_ROOT / "tasks" / "stages" / "02_server.yml"
GENERAL = PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"


def _makes_room(tests: tuple[str, ...], *, swarm: bool = True) -> bool:
    """Args:
        tests: the extra vars that narrow the tests of a deploy.
        swarm: whether the deploy runs in swarm mode.

    Returns:
        whether the server stage cleans the nodes up in this deploy.
    """
    (conditions,) = [
        task["when"]
        for task in load_yaml_any(str(STAGE))
        if (task.get("ansible.builtin.include_role") or {}).get("tasks_from")
        == "room.yml"
    ]
    off = switched_off([arg for extra in tests for arg in ("-e", extra)])
    switches = {
        name: name not in off
        for name in load_yaml_any(str(GENERAL))
        if name.startswith("DEPLOY_RUNS_")
    }
    environment = jinja2.Environment(autoescape=True)
    environment.filters["bool"] = CoreFilters().filters()["bool"]
    return all(
        environment.compile_expression(condition)(
            RUNTIME="github", IS_SWARM_MODE=swarm, **switches
        )
        for condition in conditions
    )


class TestRoomBeforeTheTests(unittest.TestCase):
    def test_every_job_makes_room_in_the_deploy_it_tests(self) -> None:
        with unittest.mock.patch.object(deploy, "parts_of", return_value=ALL_PARTS):
            for part in (SECOND, THIRD):
                with self.subTest(part=part):
                    self.assertTrue(_makes_room(deploy.tested_by("app", 0, part)))
        for part in ("", FIRST):
            with self.subTest(part=part):
                self.assertTrue(_makes_room(()))

    def test_a_deploy_without_tests_and_a_compose_deploy_leave_the_nodes(self) -> None:
        self.assertFalse(_makes_room(deploy.untested(())))
        self.assertFalse(_makes_room((), swarm=False))


if __name__ == "__main__":
    unittest.main()
