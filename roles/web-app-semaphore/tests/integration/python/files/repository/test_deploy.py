from __future__ import annotations

import unittest

from .._script_shims import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    HOST,
    deploy_env,
)
from ._recorded_task import KNOWN_HOSTS, PRINT_KNOWN_HOSTS, host_task

ROLES = ("web-app-wiki", "web-app-gitea")
VAULTED = "key: !vault |\n  $ANSIBLE_VAULT;1.1;AES256\n  6162\n"
ADMINISTRATOR = {
    "DEPLOY_LOGIN": "root",
    "DEPLOY_KNOWN_HOSTS": "",
    "SSH_AUTH_SOCK": "/nonexistent/agent.sock",
}


class WorkspaceDeployTests(unittest.TestCase):
    def setUp(self):
        self.task = host_task(self)
        for role in ROLES:
            (self.task.src / "roles" / role).mkdir(parents=True)

    def deploy(self):
        return self.task.run(
            "deploy.sh", deploy_env(ROLES=",".join(ROLES)), "devices.yml"
        )

    def test_every_ordered_role_reaches_the_deploy_as_an_id_of_its_own(self):
        done = self.deploy()
        self.assertEqual(done.returncode, 0, done.stderr)
        argv = self.task.call("infinito")["argv"]
        ids = argv[argv.index("--id") + 1 : argv.index("--limit")]
        self.assertEqual(ids, list(ROLES))
        self.assertEqual(argv[argv.index("--limit") + 1], HOST)

    def test_a_failed_deploy_ends_the_task_without_the_root_ca_play(self):
        self.task.stand_in("infinito", "exit 4\n")
        done = self.deploy()
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertNotIn("ansible-playbook", self.task.names())


class AdministratorDeployTests(unittest.TestCase):
    def setUp(self):
        self.task = host_task(self)

    def deploy(self, **changes):
        """Args:
        changes: task variables to set.

        Returns:
            The completed ``deploy.sh`` of an administrator.
        """
        return self.task.run("deploy.sh", {**ADMINISTRATOR, **changes}, "devices.yml")

    def test_the_deploy_trusts_the_pinned_host_keys(self):
        self.task.stand_in("infinito", PRINT_KNOWN_HOSTS)
        done = self.deploy(DEPLOY_KNOWN_HOSTS="\n".join(KNOWN_HOSTS))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines(), [*KNOWN_HOSTS])

    def test_a_vault_block_outside_host_vars_needs_the_password_too(self):
        for place in ("devices.yml", "group_vars/all.yml"):
            with self.subTest(place):
                vaulted = self.task.checkout / place
                vaulted.parent.mkdir(parents=True, exist_ok=True)
                vaulted.write_text(VAULTED, encoding="utf-8")
                done = self.deploy()
                vaulted.write_text("{}\n", encoding="utf-8")
                self.assertEqual(self.task.names(), [])
                self.assertIn("carries no vault password", done.stderr)
                self.assertNotEqual(done.returncode, 0, done.stderr)

    def test_no_vault_password_outlives_a_failed_deploy(self):
        (self.task.checkout / "devices.yml").write_text(VAULTED, encoding="utf-8")
        self.task.stand_in("infinito", "exit 4\n")
        done = self.deploy(DEPLOY_VAULT_PASSWORD="vault-password-4711")
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertEqual(self.task.left_behind(), [])


if __name__ == "__main__":
    unittest.main()
