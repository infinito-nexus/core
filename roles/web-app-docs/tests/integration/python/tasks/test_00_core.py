# covers: roles/web-app-docs/tasks/00_core.yml roles/web-app-docs/vars/main.yml roles/sys-svc-compose/tasks/utils/** roles/sys-svc-compose/files/python/http_request.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/** utils/** roles/web-app-dashboard/tests/integration/python/tasks/** roles/sys-svc-compose/tests/integration/python/fixtures/** roles/sys-svc-container/tests/integration/python/files/**

from __future__ import annotations

import importlib
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import KUBERNETES

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-app-docs"
INCLUDE = "ansible.builtin.include_tasks"
SHARED = "roles/sys-svc-compose/tasks/utils/"


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestBuildQueue(unittest.TestCase):
    def test_the_first_build_is_asked_for_inside_the_pod(self) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / "tasks/00_core.yml"))
        with _play.app(lambda _request: 202) as (port, asked):
            found = _play.outcome(
                ROLE,
                [task for task in tasks if SHARED in str(task.get(INCLUDE))],
                KUBERNETES,
                "docs",
                {
                    "HOST_LL": "en",
                    "RESOURCE_HOST_CPUS_OVERRIDE": 4,
                    "RESOURCE_HOST_MEM_MB_OVERRIDE": 8192,
                    "applications": {
                        ROLE: {
                            "services": {
                                "docs": {"ports": {"internal": {"http": port}}}
                            }
                        }
                    },
                },
                "docs_deployed_warm.status",
            )
        self.assertEqual((202, ["GET /deployed/"]), (found, asked))


if __name__ == "__main__":
    unittest.main()
