# covers: ansible.cfg plugins/lookup/container_address.py plugins/lookup/applications.py tasks/utils/rbac/sync/register.yml utils/roles/pod.py utils/roles/entity/name.py
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "tasks/utils/rbac/sync/register.yml"
ROLE = "web-app-pgadmin"
PLAY = {
    "DEPLOYMENT_MODE": "kubernetes",
    "STACK_HOST": "k3s-server-01",
    "applications": {ROLE: {"services": {"pgadmin": {"name": "pgadmin"}}}},
    "groups": {ROLE: ["k3s-server-01"]},
    "group_names": [ROLE],
    "rbac_sync_mode": "kubernetes",
    "rbac_sync_application_id": ROLE,
    "rbac_sync_service_key": "pgadmin",
    "rbac_sync_service_name": "",
    "rbac_sync_container": "pgadmin",
}


def _tasks() -> list[dict]:
    tasks = DataLoader().load_from_file(str(TASKS), trusted_as_template=True)
    return [inner for task in tasks for inner in task.get("block", [task])]


def _render(expression: str, **given: str) -> object:
    templar = Templar(loader=DataLoader(), variables={**PLAY, **given})
    return templar.template(_trust_as_template(expression))


def _container(**given: str) -> object:
    """
    Args:
        given: parameters of the sync that differ from ``PLAY``.

    Returns:
        What the registered hook says it acts on.
    """
    (copy,) = [task for task in _tasks() if "ansible.builtin.copy" in task]
    return _render(copy["vars"]["rbac_sync_hook"]["container"], **given)


class TestTheHookOfAServiceInPods(unittest.TestCase):
    def test_it_names_the_pods_of_the_service(self) -> None:
        self.assertEqual(_container(), {"pods": "web-app-pgadmin/pgadmin"})

    def test_it_names_the_pods_of_another_role_that_the_caller_passes(self) -> None:
        pods = "svc-db-postgres/postgres"
        self.assertEqual(_container(rbac_sync_service_name=pods), {"pods": pods})

    def test_the_run_of_the_deploy_happens_on_the_stack_host(self) -> None:
        nodes = [
            _render(task["ansible.builtin.set_fact"]["RBAC_SYNC_HOST_NODE"])
            for task in _tasks()
            if "RBAC_SYNC_HOST_NODE" in (task.get("ansible.builtin.set_fact") or {})
            and _render("{{ " + task["when"] + " }}")
        ]
        self.assertEqual(nodes, ["k3s-server-01"])


if __name__ == "__main__":
    unittest.main()
