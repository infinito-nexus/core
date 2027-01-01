# covers: roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml tasks/utils/once/flag.yml plugins/lookup/deployment.py tests/integration/ansible/playbooks/_lab.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration.ansible.playbooks._lab import PLAYBOOK, run
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

APPLY = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml"
FLAG = PROJECT_ROOT / "tasks/utils/once/flag.yml"
WENT_ON = "a step of the apply ran"


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestUnchecked(unittest.TestCase):
    def apply(self, cluster: str, *before: dict) -> tuple[int, str]:
        """
        Args:
            cluster: the group that holds the deploying host.
            before: what the deploy ran before the app.

        Returns:
            The exit status and the output of the apply step, in which every
            step but a refusal only says that it ran.
        """
        steps = [
            task
            if "ansible.builtin.assert" in task
            else {"ansible.builtin.debug": {"msg": WENT_ON}}
            for task in load_yaml_any(str(APPLY))
        ]
        content = {
            "hosts": cluster,
            "gather_facts": False,
            "vars": {
                "STACK_HOST": "one",
                "application_id": "svc-ai-tika",
                "APPLICATIONS_WHITELIST": "web-app-x,web-app-y",
            },
            "tasks": [*before, *steps],
        }
        with tempfile.TemporaryDirectory() as folder:
            return run(Path(folder), [content], {cluster: ["one"]})

    def test_a_deploy_without_the_check_changes_nothing(self) -> None:
        code, said = self.apply("svc-k8s-api")
        self.assertNotEqual(0, code)
        self.assertNotIn(WENT_ON, said)
        self.assertIn("svc-ai-tika was not changed", " ".join(said.split()))

    def test_it_is_told_the_command_with_the_apps_it_asked_for(self) -> None:
        _, said = self.apply("svc-k8s-api")
        self.assertIn("--id svc-k8s-api web-app-x web-app-y", " ".join(said.split()))

    def test_a_deploy_with_the_check_goes_on(self) -> None:
        checked = {
            "ansible.builtin.include_tasks": str(FLAG),
            "vars": {"role_name": "svc-k8s-api"},
        }
        code, said = self.apply("svc-k8s-api", checked)
        self.assertEqual(0, code, said)
        self.assertIn(WENT_ON, said)

    def test_the_own_cluster_needs_no_such_check(self) -> None:
        code, said = self.apply("svc-k3s-server")
        self.assertEqual(0, code, said)


if __name__ == "__main__":
    unittest.main()
