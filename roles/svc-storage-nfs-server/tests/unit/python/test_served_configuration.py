from __future__ import annotations

import os.path
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_HANDLERS_MAIN, ROLE_FILE_VARS_MAIN

from ._clients import ROLE

FLAVORS = ("kernel", "ganesha")
RETIRED = "SVC_STORAGE_NFS_SERVER_RETIRED_UNIT"


def _flavor_tasks(flavor: str) -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks" / "flavor" / flavor / "main.yml"))


def _served_after_retry(tasks: list[dict], failing: int) -> str:
    """
    Args:
        tasks: the tasks of one flavor.
        failing: the index of the task the first deploy stops at.

    Returns:
        The configuration the server runs with once a second deploy of the same
        inventory passed.
    """
    topics = {
        handler["listen"]
        for handler in load_yaml_any(str(ROLE / ROLE_FILE_HANDLERS_MAIN))
    }
    written = served = "previous"
    for stop in (failing, len(tasks)):
        pending = False
        for task in tasks[:stop]:
            if "ansible.builtin.template" in task and written != "current":
                written = "current"
                pending = task.get("notify") in topics
            if task.get("ansible.builtin.meta") == "flush_handlers" and pending:
                served = written
                pending = False
    return served


def _stopped_units(flavor: str, family: str, *, installed: bool) -> list[tuple]:
    """
    Args:
        flavor: the flavor the inventory selects.
        family: the ``os_family`` of the host.
        installed: whether systemd knows the unit of the other flavor.

    Returns:
        ``(unit, enabled, state)`` of every unit changed before the selected
        flavor is set up.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["splitext"] = os.path.splitext
    role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    unit = env.from_string(role_vars[RETIRED]).render(
        SVC_STORAGE_NFS_SERVER_SERVICE=role_vars["SVC_STORAGE_NFS_SERVER_SERVICE"],
        SVC_STORAGE_NFS_SERVER_FLAVOR=flavor,
        ansible_facts={"os_family": family},
    )
    answer = {"stdout": f"{unit} enabled enabled\n" if installed else ""}
    stopped = []
    for task in load_yaml_any(str(ROLE / "tasks" / "00_core.yml")):
        if str(task.get("ansible.builtin.include_tasks")).startswith("flavor/"):
            break
        module = task.get("ansible.builtin.systemd")
        if module and env.compile_expression(task["when"])(
            svc_storage_nfs_server_retired=answer
        ):
            name = env.from_string(module["name"]).render({RETIRED: unit})
            stopped.append((name, module["enabled"], module["state"]))
    return stopped


class TestServedConfiguration(unittest.TestCase):
    def test_a_repeated_deploy_serves_the_new_configuration(self):
        for flavor in FLAVORS:
            tasks = _flavor_tasks(flavor)
            for index, task in enumerate(tasks):
                if "ansible.builtin.meta" in task:
                    continue
                with self.subTest(flavor=flavor, stopped_at=task["name"]):
                    self.assertEqual(_served_after_retry(tasks, index), "current")

    def test_the_other_flavor_is_stopped_first(self):
        role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        services = role_vars["SVC_STORAGE_NFS_SERVER_SERVICE"]
        for flavor, other in (FLAVORS, FLAVORS[::-1]):
            for family in sorted(services[flavor].keys() & services[other].keys()):
                service = services[other][family].removesuffix(".service")
                with self.subTest(flavor=flavor, family=family):
                    self.assertEqual(
                        _stopped_units(flavor, family, installed=True),
                        [(f"{service}.service", False, "stopped")],
                    )

    def test_a_host_without_the_other_flavor_is_left_alone(self):
        for flavor in FLAVORS:
            with self.subTest(flavor=flavor):
                self.assertEqual(_stopped_units(flavor, "Debian", installed=False), [])


if __name__ == "__main__":
    unittest.main()
