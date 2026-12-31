# covers: roles/svc-ai-agent-broker/tasks/01_kubernetes.yml roles/sys-svc-compose/tasks/utils/kubernetes/addresses.yml roles/sys-svc-compose/tests/integration/python/test_kubernetes_one_server.py
from __future__ import annotations

import importlib
import unittest

from tests.integration.ansible.playbooks._lab import PLAYBOOK
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

servers = importlib.import_module(
    "roles.sys-svc-compose.tests.integration.python.test_kubernetes_one_server"
)
TASKS = PROJECT_ROOT / "roles/svc-ai-agent-broker/tasks/01_kubernetes.yml"


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestLostServer(unittest.TestCase):
    def test_a_lost_server_stays_closed_and_stops_no_deploy(self) -> None:
        steps = [
            task
            for task in load_yaml_any(str(TASKS))
            if "ansible.builtin.command" not in task
        ]
        done = servers.play(
            *steps,
            second=servers.AWAY,
            known=(servers._server("two", ready="Unknown"), servers._rule()),
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(servers.ADDRESS, done.stdout)
        self.assertIn(servers.SECOND_CARD, done.stdout)


if __name__ == "__main__":
    unittest.main()
