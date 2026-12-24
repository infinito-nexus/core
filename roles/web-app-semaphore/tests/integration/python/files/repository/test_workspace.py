from __future__ import annotations

import unittest

from .._semaphore_fake import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    WORKSPACE_ID,
)
from ._recorded_task import KNOWN_HOSTS, PRINT_KNOWN_HOSTS, RecordedTask

ENVIRONMENT = {
    "WORKSPACE": WORKSPACE_ID,
    "WORKSPACE_ACTION": "destroy",
    "DEPLOY_VAULT_PASSWORD": "vault-password-4711",
    "DEPLOY_LOGIN": "root",
    "DEPLOY_KNOWN_HOSTS": "\n".join(KNOWN_HOSTS),
    "SSH_AUTH_SOCK": "/nonexistent/agent.sock",
    "WORKSPACE_INVENTORY_FILE": "devices.yml",
    "BAO_FIXTURE_ROLE": "",
}


class WorkspaceScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ("python3",))

    def test_the_play_trusts_the_pinned_host_keys(self):
        self.task.stand_in("preflight.py", PRINT_KNOWN_HOSTS)
        done = self.task.run("workspace.sh", ENVIRONMENT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines()[-2:], [*KNOWN_HOSTS])

    def test_a_failed_play_reports_no_result_and_leaves_no_vault_password(self):
        self.task.stand_in("preflight.py", "exit 4\n")
        done = self.task.run("workspace.sh", ENVIRONMENT)
        self.assertEqual(self.task.names(), ["workspace.py", "preflight.py"])
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertEqual(self.task.left_behind(), [])


if __name__ == "__main__":
    unittest.main()
