# covers: roles/web-app-semaphore/** playbook-workspace.yml utils/** roles/sys-svc-container/templates/resource.yml.j2 plugins/filter/resource_filter.py
from __future__ import annotations

import copy
import unittest

from utils.sizes import docker_to_bytes

from .files.test_workspace_stop import PLAYBOOK, include, load, runs_on
from .filter_plugins.test_semaphore_capacity import WORKSPACES, load_filters
from .test_workspace_runner import render


def first_step(playbook, action):
    """Args:
    playbook: the parsed ``playbook-workspace.yml``.
    action: ``apply`` or ``destroy``.

    Returns:
        The ``tasks_from`` of the role includes the operation runs, in order.
    """
    return [
        include(task)["tasks_from"]
        for task in playbook[0]["tasks"]
        if include(task) and runs_on(task, action)
    ]


class TestWorkspaceShare(unittest.TestCase):
    def setUp(self) -> None:
        self.project = render()

    def test_a_workspace_takes_the_networks_the_check_counts(self) -> None:
        joined = {
            network
            for service in self.project["services"].values()
            for network in service["networks"]
        }
        self.assertEqual(len(joined), load_filters().NETWORKS_PER_WORKSPACE)

    def test_no_container_of_a_workspace_takes_the_whole_server(self) -> None:
        for name, service in self.project["services"].items():
            with self.subTest(name):
                self.assertGreater(docker_to_bytes(service["mem_limit"]), 0)
                self.assertGreater(int(service["pids_limit"]), 0)
                self.assertGreater(float(service["cpus"]), 0)

    def test_the_runner_takes_its_own_values_and_not_those_of_the_server(self) -> None:
        for key, value in WORKSPACES["runner"].items():
            with self.subTest(key):
                self.assertEqual(self.project["services"]["runner"][key], value)


class TestCapacityStep(unittest.TestCase):
    def test_apply_checks_the_room_before_any_role_creates(self) -> None:
        self.assertEqual(
            first_step(load(PLAYBOOK), "apply"), ["workspace_capacity", "workspace"]
        )

    def test_a_full_server_can_always_give_a_workspace_back(self) -> None:
        self.assertNotIn("workspace_capacity", first_step(load(PLAYBOOK), "destroy"))

    def test_negative_control_a_check_after_the_roles_comes_too_late(self) -> None:
        playbook = copy.deepcopy(load(PLAYBOOK))
        tasks = playbook[0]["tasks"]
        check = next(
            t for t in tasks if include(t).get("tasks_from") == "workspace_capacity"
        )
        tasks.remove(check)
        tasks.append(check)
        self.assertEqual(
            first_step(playbook, "apply"), ["workspace", "workspace_capacity"]
        )


if __name__ == "__main__":
    unittest.main()
