# covers: roles/web-app-peertube/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from typing import ClassVar

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes import _render
from tests.integration.infrastructure.kubernetes._enter import EnterCase
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import KUBERNETES

DETECT = PROJECT_ROOT / "roles/web-app-peertube/tasks/upgrade/detect.yml"
PROBE = "_peertube_db_running"


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-peertube"
    variant = 1
    pods: ClassVar = {"PEERTUBE_LOCAL_CID": "peertube"}
    accounts: ClassVar = {"peertube": 999}
    facts: ClassVar = {
        "PEERTUBE_NETNS_PYTHON": ["python3"],
        "item": "a-script.js",
        "peertube_admin_probe": {"status": 400},
        "peertube_oidc_plugin_check": {"rc": 1, "stdout": ""},
        "peertube_oidc_plugin_state": {"rc": 0},
    }

    elsewhere: ClassVar = {
        "tasks/06_object_access.yml": 1,
        "tasks/oidc/enable.yml": 7,
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"peertube"})


class TestPodCallsWithSignIn(TestPodCalls):
    variant = 0
    elsewhere: ClassVar = {
        "tasks/oidc/disable.yml": 2,
        "tasks/oidc/enable.yml": 2,
        "tasks/upgrade/detect.yml": 1,
    }


class TestDatabaseProbe(unittest.TestCase):
    def test_the_data_is_read_once_the_database_is_ready(self) -> None:
        tasks = load_yaml_any(str(DETECT))
        (probe,) = [
            task
            for step in tasks
            for task in step.get("block", ())
            if task.get("register") == PROBE
        ]
        (query,) = [
            task for task in tasks if task.get("register") == "_peertube_app_table"
        ]
        for answer, settled, read in (
            ("", True, False),
            ("false\n", False, False),
            ("true\n", True, True),
        ):
            with self.subTest(answer=answer):
                templar = _render._templar("web-app-peertube", 1, KUBERNETES)
                templar.available_variables = {
                    **templar.available_variables,
                    PROBE: {"stdout": answer},
                }
                holds = templar.evaluate_conditional
                self.assertIs(holds(trust_as_template(probe["until"])), settled)
                self.assertIs(holds(trust_as_template(query["when"])), read)


if __name__ == "__main__":
    unittest.main()
