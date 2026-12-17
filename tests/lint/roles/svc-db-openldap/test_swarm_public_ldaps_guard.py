from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE = PROJECT_ROOT / "roles/svc-db-openldap/tasks/00_core.yml"
REQUIREMENT_TITLE = "OpenLDAP LDAPS through openresty in swarm"


def _tasks() -> list[dict]:
    return load_yaml_any(str(CORE), default_if_missing=[])


def _is_guard(task: dict) -> bool:
    assertion = task.get("ansible.builtin.assert") or {}
    return REQUIREMENT_TITLE in str(assertion.get("fail_msg", ""))


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


def _is_docker(task: dict) -> bool:
    return task.get("include_tasks") == "01_docker.yml"


def _is_stream(task: dict) -> bool:
    return task.get("stack_host_template", {}).get("src") == "nginx.stream.conf.j2"


def _is_flag(task: dict) -> bool:
    return task.get("include_tasks") == "utils/once/flag.yml"


class TestTheGuardRunsEarly(unittest.TestCase):
    def test_the_guard_runs_before_any_container_is_touched(self):
        tasks = _tasks()
        self.assertLess(_index(tasks, _is_guard), _index(tasks, _is_docker))

    def test_the_guard_runs_before_the_stream_config_is_rendered(self):
        tasks = _tasks()
        self.assertLess(_index(tasks, _is_guard), _index(tasks, _is_stream))

    def test_a_guard_behind_the_docker_include_runs_too_late(self):
        tasks = list(_tasks())
        guard = tasks.pop(_index(tasks, _is_guard))
        tasks.insert(_index(tasks, _is_docker) + 1, guard)
        self.assertGreater(_index(tasks, _is_guard), _index(tasks, _is_docker))


class TestTheGuardFailsFastAndSaysWhy(unittest.TestCase):
    def test_the_guard_directly_follows_the_run_once_flag(self):
        tasks = _tasks()
        self.assertEqual(_index(tasks, _is_guard), _index(tasks, _is_flag) + 1)


if __name__ == "__main__":
    unittest.main()
