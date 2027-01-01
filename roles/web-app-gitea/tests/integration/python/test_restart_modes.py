# covers: roles/web-app-gitea/tasks/utils/restart.yml roles/web-app-gitea/vars/main.yml roles/web-app-gitea/meta/services.yml roles/sys-svc-compose/tasks/utils/swarm/** roles/sys-svc-compose/files/shell/swarm/service_converged.sh roles/sys-svc-container/files/** plugins/lookup/container_service.py plugins/lookup/container_address.py tests/integration/infrastructure/kubernetes/_tasks.py tests/integration/infrastructure/kubernetes/fixtures/container.sh
from __future__ import annotations

import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._tasks import (
    PLAYBOOK,
    Outcome,
    outcome,
)
from utils import PROJECT_ROOT
from utils.modes import COMPOSE, KUBERNETES, SWARM

ROLE = "web-app-gitea"
RESTART = PROJECT_ROOT / "roles" / ROLE / "tasks/utils/restart.yml"
RESTARTS = {
    COMPOSE: ["container restart gitea"],
    SWARM: ["container service update --force gitea_gitea"],
    KUBERNETES: [
        "rollout restart --namespace web-app-gitea deployment/gitea",
        "rollout status --namespace web-app-gitea deployment/gitea --timeout 10m",
    ],
}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRestartModes(unittest.TestCase):
    runs: ClassVar[dict[str, Outcome]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tasks = [{"ansible.builtin.include_tasks": str(RESTART)}]
        given = {
            COMPOSE: "gitea",
            SWARM: "gitea_gitea.1.lab",
            KUBERNETES: "web-app-gitea/gitea",
        }
        with ThreadPoolExecutor(len(RESTARTS)) as pool:
            started = {
                mode: pool.submit(
                    outcome,
                    ROLE,
                    "gitea",
                    tasks,
                    mode,
                    {"GITEA_LOCAL_CID": given[mode], "GITEA_HOST_NODE": "localhost"},
                )
                for mode in RESTARTS
            }
            cls.runs = {mode: done.result() for mode, done in started.items()}

    def test_gitea_starts_anew_and_answers_in_every_mode(self) -> None:
        for mode, run in self.runs.items():
            with self.subTest(mode=mode):
                self.assertEqual(0, run.code, run.log)
                restarts = [
                    call
                    for call in run.calls
                    if call.startswith(("rollout ", "container restart"))
                    or "--force" in call
                ]
                self.assertEqual(RESTARTS[mode], restarts)
                self.assertIn("/api/v1/version", run.calls[-1])


if __name__ == "__main__":
    unittest.main()
