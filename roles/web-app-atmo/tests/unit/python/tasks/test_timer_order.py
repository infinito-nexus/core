from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Iterator

ROLE = PROJECT_ROOT / "roles" / "web-app-atmo"
TASKS = ROLE / "tasks"
ENGINE = "web-app-nodered"
TIMER = "atmo-timer"
MIRROR = "atmo-mobilizon"
SIDECAR = "the sidecar follows the rendered services"
ENDED = f"the last run of {TIMER} ended"
OFF = "the engine runs only what is active"


def _render(expression: str, variables: dict) -> object:
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(trust_as_template(expression))


def _scopes(task: dict, variables: dict) -> Iterator[dict]:
    """Args:
        task: an include, with or without a loop and a condition.
        variables: what its expressions may read.

    Returns:
        What the expressions of each include that takes place may read.
    """
    control = task.get("loop_control")
    name = control["loop_var"] if control else "item"
    for value in _render(task["loop"], variables) if "loop" in task else [None]:
        scope = {**variables, name: value}
        if "when" not in task or _render(f"{{{{ {task['when']} }}}}", scope):
            yield scope


def _asked_of_the_engine(task: dict, variables: dict) -> Iterator[str]:
    """Args:
        task: an include of a part of the engine's role.
        variables: what its expressions may read.

    Returns:
        What each include that takes place starts or stops.
    """
    part = task["ansible.builtin.include_role"]["tasks_from"]
    if part == "sync/active.yml":
        variables["nodered_sync_ids"] = variables["active"]
    for _ in _scopes(task, variables):
        if part == "sync/register.yml":
            yield task["vars"]["nodered_sync_id"]
        elif part == "sync/rest.yml":
            yield f"the last run of {task['vars']['nodered_sync_id']} ended"
        elif part == "utils/deploy.yml":
            yield OFF


def _events(path: str, variables: dict) -> Iterator[str]:
    """Args:
        path: of the task file, as an include names it.
        variables: what its expressions may read; ``active`` holds the ids of the
            syncs the engine names when it is asked.

    Returns:
        What starts or stops a timer, in the order of the tasks and their includes.
    """
    place = TASKS / path.removeprefix(f"{variables['role_path']}/tasks/")
    for task in load_yaml_any(place):
        if task.get("ansible.builtin.meta") == "flush_handlers":
            yield SIDECAR
        elif "ansible.builtin.include_role" in task:
            yield from _asked_of_the_engine(task, variables)
        elif "ansible.builtin.include_tasks" in task:
            for scope in _scopes(task, variables):
                file = _render(task["ansible.builtin.include_tasks"], scope)
                yield from _events(str(file), variables)


class TestTimerOrder(unittest.TestCase):
    def _order(self, *active: str, in_nodered: bool) -> list[str]:
        variables = {
            "ATMO_TIMER_IN_NODERED": in_nodered,
            "role_path": str(ROLE),
            "active": list(active),
        }
        return list(_events("01_syncs.yml", variables))

    def test_the_old_timer_stops_before_the_new_one_starts(self) -> None:
        for what, active, in_nodered, order in (
            ("on", [TIMER], True, [SIDECAR, TIMER]),
            ("off", [], False, [OFF, ENDED, SIDECAR]),
            ("dry run", [TIMER], False, [TIMER, ENDED, SIDECAR]),
        ):
            with self.subTest(timer=what):
                self.assertEqual(self._order(*active, in_nodered=in_nodered), order)

    def test_the_mirror_starts_no_sidecar_while_the_engine_still_calls(self) -> None:
        for what, active, in_nodered in (
            ("on", [MIRROR, TIMER], True),
            ("off", [MIRROR], False),
            ("dry run", [MIRROR, TIMER], False),
        ):
            with self.subTest(timer=what):
                order = self._order(*active, in_nodered=in_nodered)
                alone = [step for step in active if step == TIMER]
                timers = self._order(*alone, in_nodered=in_nodered)
                self.assertEqual(order, [*timers, SIDECAR, MIRROR])

    def test_the_engine_gives_the_timer_up_when_it_is_not_active(self) -> None:
        (withdrawal,) = (
            task
            for task in load_yaml_any(TASKS / "utils" / "timer" / "engine.yml")
            if task.get("vars")
            == {"application_id": ENGINE, "nodered_sync_install": {}}
        )
        condition = f"{{{{ {withdrawal['when']} }}}}"
        for active, withdrawn in (([TIMER], False), ([], True)):
            with self.subTest(active=active):
                result = _render(condition, {"nodered_sync_ids": active})
                self.assertIs(result, withdrawn)


class TestRest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        lookup_loader.add_directory(str(PROJECT_ROOT / "plugins" / "lookup"))

    def test_a_cycle_may_take_as_long_as_the_sidecar_gives_it(self) -> None:
        (rest,) = load_yaml_any(TASKS / "utils" / "timer" / "rest.yml")
        for seconds in (45, 900):
            with self.subTest(seconds=seconds):
                cron = {"services": {"cron": {"timeout_seconds": seconds}}}
                variables = {"applications": {ROLE.name: cron}}
                waits = _render(rest["vars"]["nodered_sync_seconds"], variables)
                self.assertEqual(waits, seconds)


if __name__ == "__main__":
    unittest.main()
