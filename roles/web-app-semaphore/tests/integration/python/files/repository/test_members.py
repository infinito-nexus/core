from __future__ import annotations

import unittest

from .._semaphore_fake import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    WORKSPACE_ID,
)
from ._recorded_task import RecordedTask, holders

SECRET = "members-client-secret-4711"
INVITATION = "66666666-7777-4888-8999-000000000000"
RESULT = '{"workspace":"ws","members":2}'
SETTLE = f"[ \"$1\" != settle ] || printf '%s\\n' 'added alice' '{RESULT}'\n"


class MembersScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ("python3",))
        self.task.stand_in("members.py", SETTLE)

    def members(self, action, **survey):
        """Args:
        action: the ``MEMBERS_ACTION`` of the task.
        survey: the further variables the action takes.

        Returns:
            The completed ``members.sh``.
        """
        return self.task.run(
            "members.sh",
            {
                "WORKSPACE": WORKSPACE_ID,
                "WORKSPACE_SUSPENDED": "false",
                "KC_CLIENT_SECRET": SECRET,
                "MEMBERS_ACTION": action,
                **survey,
            },
        )

    def test_the_result_stays_the_last_line_behind_the_semaphore_sync(self):
        self.task.stand_in("semaphore_members.py", "echo synced alice\n")
        done = self.members("sync")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines(), ["added alice", "synced alice", RESULT]
        )

    def test_a_failed_settle_shows_its_output_and_leaves_semaphore_alone(self):
        self.task.stand_in(
            "members.py", '[ "$1" != settle ] || { echo half added; exit 4; }\n'
        )
        done = self.members("sync")
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertEqual(done.stdout, "half added\n")
        self.assertEqual(
            [(call["name"], *call["argv"]) for call in self.task.calls()],
            [("members.py", "prepare"), ("members.py", "settle")],
        )

    def test_only_an_invitation_logs_in_to_openbao(self):
        for action, survey, logins in (
            ("invite", {"INVITE_KEY": INVITATION}, 1),
            ("uninvite", {"INVITE_KEY": INVITATION}, 0),
            ("sync", {}, 0),
        ):
            with self.subTest(action):
                done = self.members(action, **survey)
                self.assertEqual(done.returncode, 0, done.stderr)
                names = self.task.names()
                self.assertEqual(names.count("login.py"), logins, names)

    def test_a_refused_openbao_login_ends_the_invitation_before_keycloak(self):
        self.task.stand_in("login.py", "exit 1\n")
        done = self.members("invite", INVITE_KEY=INVITATION)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(self.task.names(), ["login.py"])
        self.assertEqual(self.task.left_behind(), [])

    def test_the_client_secret_reaches_the_helpers_in_a_private_file_only(self):
        self.task.stand_in(
            "members.py",
            'stat -c %a "${KC_CLIENT_SECRET_FILE}"\ncat "${KC_CLIENT_SECRET_FILE}"\n',
        )
        done = self.members("list")
        self.assertEqual(done.stdout.split(), ["600", SECRET], done.stderr)
        self.assertEqual(holders(self.task.call("members.py"), SECRET), [])


if __name__ == "__main__":
    unittest.main()
