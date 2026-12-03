from __future__ import annotations

import unittest

from tests.utils.ansible_assert import assert_task, holds, message
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.packages.registry import build_registry
from utils.packages.schema import DISTRO_FAMILY
from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

from ._incus import evaluate, render

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
TASKS = ROLE / "tasks" / "00_core.yml"
TASK_LIST = load_yaml_any(str(TASKS), default_if_missing=[])
AGENT_TASK_LIST = load_yaml_any(
    str(ROLE / "tasks" / "agents.yml"), default_if_missing=[]
)
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES), default_if_missing={})
DRIVER = assert_task(TASKS, "🛑 Refuse a storage driver without copy-on-write clones")
AGENT_BRIDGE = SERVICES["incus"]["network"]["name"]
INSTANCE_BRIDGE = SERVICES["incus"]["instance_network"]["name"]


def _task_with(text: str) -> dict:
    for task in TASK_LIST + AGENT_TASK_LIST:
        if text in str(task) and "block" not in task:
            return task
    raise AssertionError(f"no task mentions {text}")


def _runs(task: dict, scope: dict) -> bool:
    conditions = task.get("when", [])
    if isinstance(conditions, str):
        conditions = [conditions]
    return all(bool(evaluate(str(condition), scope)) for condition in conditions)


def _rendered(config: dict, scope: dict) -> dict:
    return {key: render(str(value), scope) for key, value in config.items()}


def _agent_tasks(tasks: list) -> list:
    return [
        next(task for task in tasks if task.get("name") == name)
        for name in (
            "🤖 Apply the agent project",
            "🧮 Prove {{ inventory_hostname }} can hold its agent VMs",
            "🔍 Read what the running Incus daemon already holds",
        )
    ]


def _bridges(agents: bool, instances: dict) -> list:
    networks = evaluate(
        VARS["INCUS_PRESEED"]["networks"],
        {
            "INCUS_AGENTS": {"enabled": agents},
            "INCUS_INSTANCES": instances,
            "INCUS_AGENT_BRIDGE": {"name": AGENT_BRIDGE},
            "INCUS_INSTANCE_BRIDGE": {"name": INSTANCE_BRIDGE},
        },
    )
    return [network["name"] for network in networks]


def _check_agents_off(case: unittest.TestCase, tasks: list) -> None:
    socket = {"stat": {"exists": True}}
    for task in _agent_tasks(tasks):
        off = {"INCUS_AGENTS": {"enabled": False}, "svc_virt_incus_socket": socket}
        on = {"INCUS_AGENTS": {"enabled": True}, "svc_virt_incus_socket": socket}
        case.assertFalse(_runs(task, off), task["name"])
        case.assertTrue(_runs(task, on), task["name"])
    case.assertEqual(_bridges(False, {}), [])
    case.assertEqual(_bridges(False, {"pi": {"type": "container"}}), [INSTANCE_BRIDGE])
    case.assertIn(AGENT_BRIDGE, _bridges(True, {}))


def _kvm_asserted(
    expression: str, agents: bool, workspaces: bool, instances: dict
) -> bool:
    scope = {
        "INCUS_AGENTS": {"enabled": agents},
        "INCUS_WORKSPACES": {"enabled": workspaces},
        "INCUS_INSTANCES": instances,
    }
    include = _task_with("svc-virt-kata/tasks/utils/assert/kvm.yml")
    return _runs(include, {"INCUS_KVM_REQUIRED": evaluate(expression, scope)})


def _check_kvm(case: unittest.TestCase, expression: str) -> None:
    container = {"pi": {"type": "container"}}
    vm = {"vm": {"type": "virtual-machine"}, **container}
    for agents, workspaces, instances, asserted in (
        (False, False, {}, False),
        (False, False, container, False),
        (False, False, vm, True),
        (True, False, container, True),
        (False, True, container, True),
    ):
        case.assertEqual(
            _kvm_asserted(expression, agents, workspaces, instances),
            asserted,
            (agents, workspaces, instances),
        )


class TestIncusHost(unittest.TestCase):
    def test_kvm_is_required(self):
        task = _task_with("svc-virt-kata/tasks/utils/assert/kvm.yml")
        self.assertEqual(task["vars"]["assert_kvm_consumer"], "{{ application_id }}")

    def test_copy_on_write_drivers_pass(self):
        for driver in ("btrfs", "zfs", "lvm"):
            scope = {
                "INCUS_STORAGE_POOL": {"driver": driver},
                "INCUS_COW_DRIVERS": VARS["INCUS_COW_DRIVERS"],
            }
            self.assertTrue(holds(DRIVER, scope), driver)

    def test_dir_driver_is_refused(self):
        scope = {
            "INCUS_STORAGE_POOL": {"driver": "dir"},
            "INCUS_COW_DRIVERS": VARS["INCUS_COW_DRIVERS"],
        }
        self.assertFalse(holds(DRIVER, scope))
        self.assertIn("dir driver", message(DRIVER, scope))

    def test_default_pool_is_copy_on_write(self):
        self.assertIn(
            SERVICES["incus"]["storage_pool"]["driver"], VARS["INCUS_COW_DRIVERS"]
        )

    def test_project_blocks_privileged_instances_and_host_paths(self):
        config = VARS["INCUS_PROJECT_CONFIG"]
        for key, value in (
            ("restricted", "true"),
            ("restricted.containers.privilege", "unprivileged"),
            ("restricted.devices.disk", "managed"),
            ("restricted.virtual-machines.lowlevel", "block"),
        ):
            self.assertEqual(config[key], value, key)

    def test_project_carries_limits(self):
        config = VARS["INCUS_PROJECT_CONFIG"]
        self.assertIn("INCUS_MAX_RUNNING", config["limits.instances"])
        self.assertIn("warm_pool", config["limits.instances"])
        self.assertEqual(config["limits.disk"], "{{ INCUS_STORAGE_POOL.size }}")

    def test_existing_project_is_reconciled_not_only_created(self):
        create = _task_with("incus project create")
        self.assertNotIn("--config", str(create["ansible.builtin.command"]))
        reconcile = _task_with("incus project set")
        self.assertEqual(
            reconcile["loop"], "{{ svc_virt_incus_project_config.results }}"
        )
        self.assertEqual(
            reconcile["when"], "(item.stdout | trim) != (item.item.value | string)"
        )
        read = _task_with("incus project get")
        self.assertEqual(read["loop"], "{{ INCUS_PROJECT_CONFIG | dict2items }}")

    def test_agents_off_skips_the_agent_parts(self):
        _check_agents_off(self, TASK_LIST)

    def test_agent_parts_that_ignore_agents_off_fail_the_check(self):
        broken = [
            {**task, "when": "true"}
            if task.get("name") == "🤖 Apply the agent project"
            else task
            for task in TASK_LIST
        ]
        with self.assertRaises(AssertionError):
            _check_agents_off(self, broken)

    def test_kvm_is_asserted_only_for_vms(self):
        _check_kvm(self, VARS["INCUS_KVM_REQUIRED"])

    def test_kvm_asserted_for_any_instance_fails_the_check(self):
        broken = (
            "(INCUS_AGENTS.enabled | bool) or (INCUS_WORKSPACES.enabled | bool)"
            " or (INCUS_INSTANCES | length > 0)"
        )
        with self.assertRaises(AssertionError):
            _check_kvm(self, broken)

    def test_the_agent_bridge_never_nats_and_the_instance_bridge_follows_nat(self):
        rendered = {}
        for ipv4, nat in (("10.10.0.1/24", True), ("10.20.0.1/24", False)):
            scope = {
                "INCUS_NETWORK": {"name": AGENT_BRIDGE, "ipv4": ipv4},
                "INCUS_INSTANCE_NETWORK": {
                    "name": INSTANCE_BRIDGE,
                    "ipv4": ipv4,
                    "nat": nat,
                },
            }
            agent = _rendered(VARS["INCUS_AGENT_BRIDGE"]["config"], scope)
            rendered[nat] = _rendered(VARS["INCUS_INSTANCE_BRIDGE"]["config"], scope)
            self.assertEqual(agent["ipv4.address"], ipv4)
            self.assertEqual(rendered[nat]["ipv4.address"], ipv4)
            rendered[("agent", nat)] = agent["ipv4.nat"]
        self.assertNotEqual(rendered[True]["ipv4.nat"], rendered[False]["ipv4.nat"])
        for nat in (True, False):
            self.assertEqual(rendered[("agent", nat)], rendered[False]["ipv4.nat"])

    def test_preseed_change_is_reported_from_a_real_diff(self):
        names = [task.get("name", "") for task in TASK_LIST]
        report = TASK_LIST[
            names.index("🔍 Report whether the preseed changed the Incus configuration")
        ]
        self.assertEqual(
            report["changed_when"],
            "svc_virt_incus_after.stdout != svc_virt_incus_before.stdout",
        )

    def test_capacity_counts_the_pool_and_the_running_vms(self):
        task = _task_with("svc-ai-agent-broker/tasks/utils/vm/capacity.yml")
        self.assertEqual(
            task["vars"]["vm_capacity_pool_size"], "{{ INCUS_STORAGE_POOL.size }}"
        )
        running = task["vars"]["vm_capacity_running_memory"]
        self.assertIn("selectattr('project', 'equalto', INCUS_PROJECT)", running)
        self.assertIn("state.memory.usage", running)
        self.assertEqual(task["vars"]["vm_capacity_own_disk"], 0)

    def test_platforms_match_the_distribution_check(self):
        meta = load_yaml_any(str(ROLE / ROLE_FILE_META_MAIN), default_if_missing={})
        galaxy = {p["name"] for p in meta["galaxy_info"]["platforms"]}
        family_of = {
            "ArchLinux": "Archlinux",
            "Debian": "Debian",
            "Ubuntu": "Debian",
            "EL": "RedHat",
            "Fedora": "RedHat",
        }
        families = {family_of[name] for name in galaxy}
        self.assertEqual(families, set(VARS["INCUS_OS_FAMILIES"]))
        incus = build_registry(PROJECT_ROOT)["incus"]
        self.assertEqual(
            {DISTRO_FAMILY.get(key, key) for key in incus.mapping},
            set(VARS["INCUS_OS_FAMILIES"]),
        )


if __name__ == "__main__":
    unittest.main()
