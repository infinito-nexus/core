# covers: roles/web-svc-loki/tasks/00_core.yml roles/web-svc-loki/vars/main.yml roles/web-svc-loki/tests/e2e/cli/http_get.sh roles/sys-svc-compose/tasks/utils/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/** utils/** roles/web-svc-loki/tests/integration/python/tasks/** roles/web-app-dashboard/tests/integration/python/tasks/** roles/sys-svc-compose/tests/integration/python/fixtures/** roles/sys-svc-container/tests/integration/python/files/**

from __future__ import annotations

import importlib
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import KUBERNETES

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-svc-loki"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks/00_core.yml"
WAIT = "⏳ Wait until Loki answers /ready"


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestReady(unittest.TestCase):
    def test_a_pod_of_an_image_without_python_asks_until_loki_is_ready(self) -> None:
        tasks = [
            task
            for task in load_yaml_any(str(TASKS))
            if task.get("name", "").startswith(WAIT)
        ]
        answers = iter((503, 200))
        with _play.app(lambda _request: next(answers)) as (port, asked):
            ended = _play.outcome(
                ROLE,
                tasks,
                KUBERNETES,
                "gateway",
                {
                    "IS_STACK_HOST": True,
                    "LOKI_HOST_NODE": "localhost",
                    "LOKI_LOCAL_CID": f"{ROLE}/loki",
                    "LOKI_SERVICE_URL": f"http://127.0.0.1:{port}",
                    "application_id": ROLE,
                    "applications": {ROLE: {}},
                },
                "loki_pod_ready.attempts",
            )
        self.assertEqual((2, ["GET /ready"] * 2), (ended, asked))


if __name__ == "__main__":
    unittest.main()
