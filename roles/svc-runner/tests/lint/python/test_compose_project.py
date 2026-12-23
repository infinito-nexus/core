import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = PROJECT_ROOT / "roles" / "svc-runner"
COMPOSE_FILE_LOOKUP = "lookup('container', application_id, 'files.compose')"
TEMPLATE_MODULES = ("template", "ansible.builtin.template", "stack_host_template")


def _role_tasks():
    tasks = []
    for path in sorted((ROLE / "tasks").glob("*.yml")):
        tasks.extend(load_yaml_any(str(path)) or [])
    return tasks


def _task_module(task, names):
    for name in names:
        if name in task:
            return task[name]
    return None


def _notifies(task):
    notify = task.get("notify", [])
    return [notify] if isinstance(notify, str) else list(notify)


class TestRunnerComposeFlow(unittest.TestCase):
    def test_role_runs_no_compose_up_of_its_own(self):
        own_ups = [
            task.get("name")
            for task in _role_tasks()
            if " up " in str(task.get("ansible.builtin.shell", ""))
            or " up " in str(task.get("ansible.builtin.command", ""))
            or " up " in str(task.get("shell", ""))
            or " up " in str(task.get("command", ""))
        ]
        self.assertEqual(own_ups, [])

    def test_role_hands_the_stack_to_the_default_compose_flow(self):
        tasks = _role_tasks()
        includes = [
            index
            for index, task in enumerate(tasks)
            if (
                _task_module(task, ("include_role", "ansible.builtin.include_role"))
                or {}
            ).get("name")
            == "sys-svc-compose"
            and "tasks_from"
            not in _task_module(task, ("include_role", "ansible.builtin.include_role"))
        ]
        self.assertEqual(len(includes), 1, includes)
        flushes = [
            index
            for index, task in enumerate(tasks)
            if _task_module(task, ("meta", "ansible.builtin.meta")) == "flush_handlers"
        ]
        self.assertTrue(flushes, "no flush_handlers after the compose include")
        self.assertGreater(max(flushes), includes[0])

    def test_every_compose_render_lands_in_the_default_instance_dir(self):
        self.assertTrue((ROLE / ROLE_FILE_TEMPL_COMPOSE).is_file())
        renders = [
            task
            for task in _role_tasks()
            if str((_task_module(task, TEMPLATE_MODULES) or {}).get("src", ""))
            == Path(ROLE_FILE_TEMPL_COMPOSE).name
        ]
        for task in renders:
            dest = _task_module(task, TEMPLATE_MODULES)["dest"]
            self.assertEqual(
                dest.replace(" ", ""),
                "{{" + COMPOSE_FILE_LOOKUP.replace(" ", "") + "}}",
                task.get("name"),
            )
            self.assertIn("compose-up", _notifies(task), task.get("name"))


if __name__ == "__main__":
    unittest.main()
