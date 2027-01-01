# covers: roles/web-app-dashboard/tasks/_instance_wait.yml roles/web-app-dashboard/vars/main.yml roles/sys-svc-compose/tasks/utils/** roles/sys-svc-compose/files/python/http_request.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/** utils/** roles/web-app-dashboard/tests/integration/python/tasks/** roles/sys-svc-compose/tests/integration/python/fixtures/** roles/sys-svc-container/tests/integration/python/files/**

from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.modes import KUBERNETES

from ._play import PLAYBOOK, app, outcome

ROLE = "web-app-dashboard"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks/_instance_wait.yml"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestInstanceWait(unittest.TestCase):
    def test_the_pod_of_the_dashboard_is_asked_from_inside(self) -> None:
        with app(lambda _request: 200) as (port, asked):
            found = outcome(
                ROLE,
                [{"ansible.builtin.include_tasks": str(TASKS)}],
                KUBERNETES,
                "dashboard",
                {
                    "dashboard_instance": {"network": "clearnet", "label": ""},
                    "applications": {
                        ROLE: {
                            "services": {
                                "dashboard": {"ports": {"internal": {"http": port}}}
                            }
                        }
                    },
                },
                "dashboard_http.status",
            )
        self.assertEqual((200, ["GET /"]), (found, asked))


if __name__ == "__main__":
    unittest.main()
