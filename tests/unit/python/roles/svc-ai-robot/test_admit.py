from __future__ import annotations

import copy
import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-ai-robot"
TASKS = load_yaml_any(
    str(ROLE / "tasks" / "utils" / "admit.yml"), default_if_missing=[]
)
ROBOT_VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
AGENT_HOST = "pi-agent"
PARENT_HOST = "pi"
ALONE = ["svc-ai-robot", "web-app-hermes"]


def _environment() -> Environment:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = lambda value: str(value).lower() in ("true", "yes", "1")
    env.tests["match"] = lambda value, pattern: (
        re.match(pattern, str(value)) is not None
    )
    return env


def _evaluate(expression: str, scope: dict) -> object:
    inner = str(expression).strip()
    if inner.startswith("{{") and inner.endswith("}}"):
        inner = inner[2:-2]
    return _environment().compile_expression(inner)(**scope)


def _conditions(task: dict, key: str) -> list:
    value = task.get(key, [])
    return value if isinstance(value, list) else [value]


def _admitted(tasks: list, flavor: str, scope: dict) -> bool:
    """Args:
        tasks: the task list of admit.yml.
        flavor: the value services.robot.isolation resolves to.
        scope: the inventory facts the tasks read.

    Returns:
        Whether every assertion whose ``when`` holds passes, in task order.
    """
    scope = dict(scope)
    for task in tasks:
        if "ansible.builtin.include_vars" in task:
            scope[task["ansible.builtin.include_vars"]["name"]] = {
                **ROBOT_VARS,
                "ROBOT_ISOLATION": flavor,
            }
        elif "ansible.builtin.set_fact" in task:
            for key, value in task["ansible.builtin.set_fact"].items():
                scope[key] = _evaluate(value, scope)
        elif "ansible.builtin.assert" in task:
            if not all(_evaluate(c, scope) for c in _conditions(task, "when")):
                continue
            if not all(
                _evaluate(c, scope) for c in task["ansible.builtin.assert"]["that"]
            ):
                return False
    return True


def _scope(**overrides) -> dict:
    scope = {
        "ROBOT_DEVICE_ALLOWLIST": ["/dev/ttyUSB0"],
        "ROBOT_DEVICE_HOTPLUG": [],
        "group_names": ["svc-ai-robot", "web-app-hermes", "web-app-nextcloud"],
        "admit_agent_role": "web-app-hermes",
        "groups": {},
        "SANDBOX_RUNTIME": "runsc",
        "inventory_hostname": AGENT_HOST,
        "ansible_connection": "ssh",
        "hostvars": {},
    }
    scope.update(overrides)
    return scope


def _incus_scope(instance_type: str | None, **overrides) -> dict:
    instances = {AGENT_HOST: {"type": instance_type}} if instance_type else {}
    parent = {
        "group_names": ["svc-virt-incus", "web-app-nextcloud"],
        "applications": {
            "svc-virt-incus": {"services": {"incus": {"instances": instances}}}
        },
    }
    return _scope(
        **{
            "ansible_connection": "community.general.incus",
            "ROBOT_PARENT_HOST": PARENT_HOST,
            "hostvars": {PARENT_HOST: parent, AGENT_HOST: {}},
            **overrides,
        }
    )


KATA = ["svc-ai-robot", "svc-virt-kata", "web-app-hermes", "web-app-nextcloud"]
CASES = (
    (
        "incus-vm next to a web app",
        "incus-vm",
        _incus_scope("virtual-machine"),
        False,
    ),
    (
        "incus-container next to a web app",
        "incus-container",
        _incus_scope("container"),
        False,
    ),
    (
        "incus-vm alone",
        "incus-vm",
        _incus_scope("virtual-machine", group_names=ALONE),
        True,
    ),
    (
        "incus-container alone",
        "incus-container",
        _incus_scope("container", group_names=ALONE),
        True,
    ),
    (
        "kata next to a web app",
        "kata",
        _scope(group_names=KATA, SANDBOX_RUNTIME="kata"),
        True,
    ),
    ("docker next to a web app", "docker", _scope(), False),
    ("docker alone", "docker", _scope(group_names=ALONE), True),
    ("kata without the kata runtime", "kata", _scope(group_names=KATA), False),
    ("kata without svc-virt-kata", "kata", _scope(SANDBOX_RUNTIME="kata"), False),
    (
        "incus-vm in a container instance",
        "incus-vm",
        _incus_scope("container", group_names=ALONE),
        False,
    ),
    (
        "incus-container without an instance",
        "incus-container",
        _incus_scope(None, group_names=ALONE),
        False,
    ),
    (
        "incus-vm over ssh",
        "incus-vm",
        _incus_scope("virtual-machine", group_names=ALONE, ansible_connection="ssh"),
        False,
    ),
    (
        "incus-vm without a parent host",
        "incus-vm",
        _scope(group_names=ALONE, ansible_connection="community.general.incus"),
        False,
    ),
    ("unknown flavor", "chroot", _scope(group_names=ALONE), False),
    (
        "hotplug camera without static devices",
        "incus-container",
        _incus_scope(
            "container",
            group_names=ALONE,
            ROBOT_DEVICE_ALLOWLIST=[],
            ROBOT_DEVICE_HOTPLUG=["video4linux"],
        ),
        True,
    ),
    (
        "unknown hotplug class",
        "incus-container",
        _incus_scope("container", group_names=ALONE, ROBOT_DEVICE_HOTPLUG=["ttyUSB"]),
        False,
    ),
    (
        "kata with a hotplug class",
        "kata",
        _scope(
            group_names=KATA,
            SANDBOX_RUNTIME="kata",
            ROBOT_DEVICE_HOTPLUG=["video4linux"],
        ),
        False,
    ),
    (
        "multi-node swarm",
        "incus-vm",
        _incus_scope(
            "virtual-machine",
            group_names=ALONE,
            groups={"svc-swarm-node": ["a", "b"]},
        ),
        False,
    ),
)


def _check(case: unittest.TestCase, tasks: list) -> None:
    for label, flavor, scope, admitted in CASES:
        case.assertEqual(_admitted(tasks, flavor, scope), admitted, label)


class TestAdmit(unittest.TestCase):
    def test_each_flavor_is_admitted_or_refused(self):
        _check(self, TASKS)

    def test_refusing_every_foreign_app_fails_the_check(self):
        broken = [
            *copy.deepcopy(TASKS),
            {"ansible.builtin.assert": {"that": ["_admit_foreign_apps | length == 0"]}},
        ]
        with self.assertRaises(AssertionError):
            _check(self, broken)

    def test_guarding_only_docker_fails_the_check(self):
        broken = copy.deepcopy(TASKS)
        for task in broken:
            that = task.get("ansible.builtin.assert", {}).get("that", [])
            if "_admit_foreign_apps | length == 0" in str(that):
                that[0] = (
                    "ROBOT_ISOLATION != 'docker' or (_admit_foreign_apps | length == 0)"
                )
        with self.assertRaises(AssertionError):
            _check(self, broken)

    def test_an_empty_device_grant_is_refused(self):
        scope = _incus_scope(
            "virtual-machine", group_names=ALONE, ROBOT_DEVICE_ALLOWLIST=[]
        )
        self.assertFalse(_admitted(TASKS, "incus-vm", scope))

    def test_admitting_hotplug_under_kata_fails_the_check(self):
        broken = [
            task
            for task in copy.deepcopy(TASKS)
            if "kata' or (ROBOT_DEVICE_HOTPLUG"
            not in str(task.get("ansible.builtin.assert", {}).get("that", []))
        ]
        self.assertLess(len(broken), len(TASKS))
        with self.assertRaises(AssertionError):
            _check(self, broken)

    def test_admitting_any_hotplug_class_fails_the_check(self):
        broken = copy.deepcopy(TASKS)
        for task in broken:
            if "ROBOT_HOTPLUG_CLASSES" in task.get("ansible.builtin.set_fact", {}):
                task["ansible.builtin.set_fact"]["ROBOT_HOTPLUG_CLASSES"] = (
                    "{{ {'video4linux': {}, 'sound': {}, 'ttyUSB': {}} }}"
                )
        with self.assertRaises(AssertionError):
            _check(self, broken)


if __name__ == "__main__":
    unittest.main()
