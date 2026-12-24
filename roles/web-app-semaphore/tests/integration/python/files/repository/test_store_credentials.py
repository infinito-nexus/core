from __future__ import annotations

import unittest

from ._recorded_task import KNOWN_HOSTS, PRINT_KNOWN_HOSTS, RecordedTask, holders

VAULT_PASSWORD = "vault-password-4711"
WRITER_TOKEN = "s.store-credentials-writer"
ENVIRONMENT = {
    "DEPLOY_VAULT_PASSWORD": VAULT_PASSWORD,
    "DEPLOY_LOGIN": "root",
    "DEPLOY_KNOWN_HOSTS": "",
    "SSH_AUTH_SOCK": "/nonexistent/agent.sock",
    "WORKSPACE_INVENTORY_FILE": "devices.yml",
    "BAO_STORE_CREDENTIALS_ROLE": "store-credentials",
    "BAO_FIXTURE_ROLE": "",
}


class StoreCredentialsScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ("python3",))
        self.task.stand_in("login.py", f'printf %s {WRITER_TOKEN} >"$1"\n')

    def rotate(self, **changes):
        """Args:
        changes: task variables to set; None drops one.

        Returns:
            The completed ``store-credentials.sh``.
        """
        return self.task.run("store-credentials.sh", {**ENVIRONMENT, **changes})

    def rotations(self):
        """Returns:
        The step of every ``rotate_store_credentials.py`` call of the last run.
        """
        return [
            call["argv"][0]
            for call in self.task.calls()
            if call["name"] == "rotate_store_credentials.py"
        ]

    def test_the_rotation_gets_the_plan_of_the_play_and_the_writer_token(self):
        self.task.stand_in(
            "rotate_store_credentials.py",
            'case "$1" in\n'
            "plan) echo planned ;;\n"
            'rotate) cat "$2" "${BAO_TOKEN_FILE}" ;;\n'
            "esac\n",
        )
        done = self.rotate()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines()[-2:], ["planned", WRITER_TOKEN])

    def test_a_failed_play_ends_the_task_before_the_rotation(self):
        self.task.stand_in("preflight.py", "exit 4\n")
        done = self.rotate()
        self.assertEqual(self.rotations(), ["plan"], done.stderr)
        self.assertEqual(done.returncode, 4, done.stderr)

    def test_neither_the_vault_password_nor_the_writer_token_outlives_the_task(self):
        for outcome, status in (("finished", 0), ("failed", 4)):
            with self.subTest(play=outcome):
                self.task.stand_in("preflight.py", f"exit {status}\n")
                done = self.rotate()
                self.assertIn("preflight.py", self.task.names(), done.stderr)
                self.assertEqual(self.task.left_behind(), [])

    def test_the_vault_password_reaches_the_play_in_a_read_only_file_only(self):
        self.task.stand_in(
            "preflight.py",
            'while [ "$1" != --vault-password-file ]; do shift; done\n'
            'stat -c %a "$2"\n'
            'cat "$2"\n',
        )
        done = self.rotate()
        self.assertEqual(done.stdout.split()[-2:], ["400", VAULT_PASSWORD], done.stderr)
        for call in self.task.calls():
            with self.subTest(call["name"]):
                self.assertEqual(holders(call, VAULT_PASSWORD), [])

    def test_the_play_trusts_the_pinned_host_keys(self):
        self.task.stand_in("preflight.py", PRINT_KNOWN_HOSTS)
        done = self.rotate(DEPLOY_KNOWN_HOSTS="\n".join(KNOWN_HOSTS))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines()[-2:], [*KNOWN_HOSTS])

    def test_an_incomplete_task_never_logs_in_as_the_writer(self):
        cases = {
            "no vault password": {"DEPLOY_VAULT_PASSWORD": ""},
            "no login": {"DEPLOY_LOGIN": ""},
            "no known_hosts variable": {"DEPLOY_KNOWN_HOSTS": None},
            "no deploy key": {"SSH_AUTH_SOCK": ""},
            "an inventory the checkout lacks": {"WORKSPACE_INVENTORY_FILE": "gone.yml"},
        }
        for case, change in cases.items():
            with self.subTest(case):
                done = self.rotate(**change)
                self.assertEqual(self.task.names(), [], done.stderr)
                self.assertNotEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
