# covers: roles/web-app-penpot/tasks/** roles/web-app-penpot/vars/main.yml roles/web-app-penpot/meta/services.yml roles/sys-svc-compose/tasks/utils/** roles/sys-svc-compose/files/shell/swarm/service_converged.sh roles/sys-svc-container/files/** plugins/lookup/container_address.py tests/integration/infrastructure/kubernetes/_tasks.py tests/integration/infrastructure/kubernetes/fixtures/container.sh
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._tasks import PLAYBOOK, outcome
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

ROLE = "web-app-penpot"
TASKS = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_TASKS_MAIN


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheDeployWaitsForTheBackend(unittest.TestCase):
    def run_in(self, mode: str):
        (wait,) = [task for task in load_yaml_any(str(TASKS)) if "block" in task]
        given = {"wait_timeout": 5, "resolve_converge_retries": 1}
        return outcome(ROLE, "backend", [wait], mode, given)

    def test_a_ready_pod_is_not_asked_for_its_process(self) -> None:
        run = self.run_in(KUBERNETES)
        self.assertEqual(0, run.code, run.log)
        self.assertEqual([], [call for call in run.calls if "State.Pid" in call])

    def test_a_container_is_still_asked_for_its_port(self) -> None:
        asked = [call for call in self.run_in(COMPOSE).calls if "State.Pid" in call]
        self.assertTrue(asked)
        self.assertTrue(asked[0].endswith("penpot-backend"), asked[0])


if __name__ == "__main__":
    unittest.main()
