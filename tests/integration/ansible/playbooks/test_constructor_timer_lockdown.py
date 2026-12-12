import unittest

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

CONSTRUCTOR = PROJECT_ROOT / "tasks" / "stages" / "01_constructor.yml"
DESTRUCTOR = PROJECT_ROOT / "tasks" / "stages" / "03_destructor.yml"
SYS_SERVICE_CORE = PROJECT_ROOT / "roles" / "sys-service" / "tasks" / "00_core.yml"
PLAYBOOK = PROJECT_ROOT / "playbook.yml"
LOCKDOWN = "02_lockdown.yml"
UNLOCK = "02_unlock.yml"
UNLOCKED_FLAG = "deploy_timers_unlocked"
STAGE_FILES = (
    "tasks/stages/01_constructor.yml",
    "tasks/stages/02_{{ host_type }}.yml",
    "tasks/stages/03_destructor.yml",
)
RUN_ONCE_GUARD = "run_once_sys_service is not defined"
PRE_LOCK_ROLES = {"sys-version"}
PRE_LOCK_INCLUDES = {
    "./tasks/utils/apt/ready.yml",
    "./tasks/utils/constructor/variables.yml",
}


def _included_role(task: dict) -> str | None:
    args = task.get("ansible.builtin.include_role") or task.get("include_role")
    return args.get("name") if isinstance(args, dict) else None


def _deploy_work(task: dict) -> bool:
    role = _included_role(task)
    if role is not None:
        return role not in PRE_LOCK_ROLES
    tasks_file = task.get("ansible.builtin.include_tasks") or task.get("include_tasks")
    if tasks_file is not None:
        return tasks_file not in PRE_LOCK_INCLUDES
    return "block" in task


def _flattened(tasks: list[dict]) -> list[dict]:
    flat: list[dict] = []
    for task in tasks:
        flat.append(task)
        for section in ("block", "rescue", "always"):
            flat += _flattened(task.get(section, []))
    return flat


def _destructor_always() -> list[dict]:
    destructor = load_yaml_any(str(DESTRUCTOR))
    return [
        inner for task in destructor for inner in _flattened(task.get("always", []))
    ]


class TestConstructorLocksTimersFirst(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = load_yaml_any(str(CONSTRUCTOR))
        self.locks = [
            index
            for index, task in enumerate(self.tasks)
            if _included_role(task) == "sys-service"
        ]

    def test_the_constructor_includes_sys_service_once(self):
        self.assertEqual(
            len(self.locks),
            1,
            "the constructor must include sys-service exactly once to stop the "
            "services and lock the timers before any deploy work",
        )

    def test_the_lock_precedes_every_deploy_step(self):
        lock = self.locks[0] if self.locks else len(self.tasks)
        early = [task.get("name") for task in self.tasks[:lock] if _deploy_work(task)]

        self.assertEqual(
            early,
            [],
            "a timer that fires before the lock (the 01:00 container backup) "
            "stops containers the deploy is bringing up",
        )

    def test_the_lock_only_depends_on_the_run_once_flag(self):
        self.assertTrue(self.locks)
        self.assertEqual(self.tasks[self.locks[0]].get("when"), RUN_ONCE_GUARD)

    def test_sys_service_core_runs_the_lockdown(self):
        core = load_yaml_any(str(SYS_SERVICE_CORE))

        self.assertIn(
            LOCKDOWN,
            [task.get("include_tasks") for task in core],
        )

    def test_the_destructor_unlocks_the_timers_in_always(self):
        unlocks = [
            inner
            for inner in _destructor_always()
            if (inner.get("include_role") or {}).get("tasks_from") == "02_unlock.yml"
        ]

        self.assertEqual(len(unlocks), 1)

    def test_the_destructor_marks_its_unlock_so_no_rescue_repeats_it(self):
        always = _destructor_always()
        unlock = next(
            index
            for index, inner in enumerate(always)
            if (inner.get("include_role") or {}).get("tasks_from") == UNLOCK
        )
        marks = [
            index
            for index, inner in enumerate(always)
            if UNLOCKED_FLAG in (inner.get("ansible.builtin.set_fact") or {})
        ]

        self.assertEqual(len(marks), 1)
        self.assertGreater(marks[0], unlock)


def _stage_file(task: dict) -> str | None:
    target = task.get("ansible.builtin.include_tasks") or task.get("include_tasks")
    return target if isinstance(target, str) else None


class TestPlaybookUnlocksTimersOnFailure(unittest.TestCase):
    def setUp(self) -> None:
        play = load_yaml_any(str(PLAYBOOK))[0]
        self.play = play
        self.stages = [
            task
            for task in play.get("tasks", [])
            if any(
                _stage_file(inner) == STAGE_FILES[0] for inner in task.get("block", [])
            )
        ]

    def test_the_playbook_runs_the_constructor_before_any_deploy_stage(self):
        self.assertEqual(len(self.stages), 1)
        order = [_stage_file(task) for task in self.stages[0]["block"]]

        self.assertEqual(
            [stage for stage in order if stage in STAGE_FILES],
            list(STAGE_FILES),
        )
        self.assertEqual(order[0], STAGE_FILES[0])

    def test_no_deploy_stage_runs_outside_the_guarded_block(self):
        outside = [
            _stage_file(task)
            for section in ("pre_tasks", "tasks", "post_tasks")
            for task in self.play.get(section, [])
            if _stage_file(task) in STAGE_FILES
        ]

        self.assertEqual(outside, [])

    def test_a_failure_after_the_early_lock_reaches_the_unlock(self):
        self.assertEqual(len(self.stages), 1)
        rescue = self.stages[0].get("rescue", [])
        unlocks = [
            index
            for index, task in enumerate(rescue)
            if (task.get("ansible.builtin.include_role") or {}).get("tasks_from")
            == UNLOCK
        ]

        self.assertEqual(
            len(unlocks),
            1,
            "any_errors_fatal aborts before the destructor, so the rescue of "
            "the stage block must unlock the timers the constructor locked",
        )
        self.assertEqual(
            rescue[unlocks[0]].get("when"),
            ["run_once_sys_service is defined", f"{UNLOCKED_FLAG} is not defined"],
        )
        self.assertTrue(
            any("ansible.builtin.fail" in task for task in rescue[unlocks[0] + 1 :]),
            "the rescue must fail the play again after the unlock",
        )


if __name__ == "__main__":
    unittest.main()
