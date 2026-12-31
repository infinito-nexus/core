# covers: roles/web-app-odoo/tasks/** roles/web-app-odoo/vars/main.yml roles/web-app-odoo/meta/services.yml roles/sys-svc-compose/tasks/utils/swarm/** roles/sys-svc-compose/files/shell/swarm/service_converged.sh roles/sys-svc-container/files/** plugins/lookup/container_service.py plugins/lookup/container_address.py tests/integration/infrastructure/kubernetes/_tasks.py tests/integration/infrastructure/kubernetes/fixtures/container.sh

from __future__ import annotations

import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import Any, ClassVar

from tests.integration.infrastructure.kubernetes._tasks import (
    PLAYBOOK,
    Outcome,
    outcome,
)
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = "web-app-odoo"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks"
MARKER = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_VARS_MAIN))[
    "ODOO_UPDATE_MARKER"
]
RESTARTS = {
    COMPOSE: ["container restart odoo"],
    SWARM: ["container service update --force odoo_odoo"],
    KUBERNETES: [
        "rollout restart --namespace web-app-odoo deployment/odoo",
        "rollout status --namespace web-app-odoo deployment/odoo --timeout 10m",
    ],
}


def _update_tasks() -> list[dict[str, Any]]:
    """
    Returns:
        The tasks from the update marker on, without the language that follows.
    """
    tasks = load_yaml_any(str(TASKS / "03_install_modules.yml"))
    start = next(
        number
        for number, task in enumerate(tasks)
        if "touch" in str(task.get("ansible.builtin.shell"))
    )
    return [
        task
        for task in tasks[start:]
        if task.get("include_tasks") != "03_install_modules/language.yml"
    ]


def _included(path: str) -> list[dict[str, Any]]:
    return [{"ansible.builtin.include_tasks": str(TASKS / path)}]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRestartModes(unittest.TestCase):
    runs: ClassVar[dict[tuple[str, str], Outcome]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        steps = {
            "schema": _included("02_init_database/bootstrap_schema.yml"),
            "settings": _included("09_reload_provisioned_config.yml"),
            "update": _update_tasks(),
        }
        wanted = [
            (step, mode)
            for step in steps
            for mode in RESTARTS
            if (step, mode) != ("update", SWARM)
        ]
        variables = {
            "ODOO_LOCAL_CID": "web-app-odoo/odoo",
            "ODOO_HOST_NODE": "localhost",
        }
        with ThreadPoolExecutor(4) as pool:
            started = {
                (step, mode): pool.submit(
                    outcome, ROLE, "odoo", steps[step], mode, variables
                )
                for step, mode in wanted
            }
            cls.runs = {run: done.result() for run, done in started.items()}

    def test_the_server_starts_anew_in_every_mode(self) -> None:
        for (step, mode), run in self.runs.items():
            with self.subTest(step=step, mode=mode):
                self.assertEqual(0, run.code, run.log)
                restarts = [
                    call
                    for call in run.calls
                    if call.startswith(("rollout ", "container restart"))
                    or "--force" in call
                ]
                self.assertEqual(RESTARTS[mode], restarts)

    def test_a_pod_gets_the_update_marker_before_it_ends(self) -> None:
        calls = self.runs["update", KUBERNETES].calls
        self.assertEqual(["touch", MARKER], calls[0].split()[-2:])
        self.assertTrue(calls[1].startswith("rollout restart"), calls)


if __name__ == "__main__":
    unittest.main()
