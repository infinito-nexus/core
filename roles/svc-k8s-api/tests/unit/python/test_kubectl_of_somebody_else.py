# covers: roles/svc-k8s-api/tasks/00_core.yml roles/svc-k8s-api/vars/main.yml
"""The role links its own kubectl and never replaces one it did not put there."""

from __future__ import annotations

import unittest

from tests.utils.ansible_assert import assert_task, holds, message
from utils import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "svc-k8s-api" / "tasks" / "00_core.yml"
SCRIPT = "/usr/local/lib/infinito/kubernetes/kubectl.sh"
KUBECTL = "/usr/local/bin/kubectl"


class TestKubectlOfSomebodyElse(unittest.TestCase):
    def setUp(self) -> None:
        self.task = assert_task(TASKS, "🛑 Leave a kubectl of somebody else alone")

    def _holds(self, **stat: object) -> bool:
        return holds(
            self.task,
            {"k8s_api_kubectl": {"stat": stat}, "K8S_API_KUBECTL_SCRIPT": SCRIPT},
        )

    def test_the_first_deploy_and_every_later_one_go_on(self) -> None:
        self.assertTrue(self._holds(exists=False))
        self.assertTrue(self._holds(exists=True, islnk=True, lnk_target=SCRIPT))

    def test_a_program_or_a_link_of_somebody_else_stops_the_deploy(self) -> None:
        self.assertFalse(self._holds(exists=True, islnk=False))
        self.assertFalse(
            self._holds(exists=True, islnk=True, lnk_target="/usr/local/bin/k3s")
        )

    def test_the_message_names_the_file(self) -> None:
        self.assertIn(KUBECTL, message(self.task, {"K8S_API_KUBECTL": KUBECTL}))


if __name__ == "__main__":
    unittest.main()
