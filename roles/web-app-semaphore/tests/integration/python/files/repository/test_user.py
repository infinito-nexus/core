from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT

from ._recorded_task import RecordedTask, holders

USER = "11111111-2222-4333-8444-555555555555"
SECRET = "members-client-secret-4711"
ERASE = {"USER_ACTION": "erase", "USER_ID": USER, "KC_CLIENT_SECRET": SECRET}


class UserScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ("python3",))

    def test_anything_but_the_erase_of_one_user_id_reaches_no_helper(self):
        cases = {
            "another action": ({"USER_ACTION": "disable"}, "USER_ACTION is malformed"),
            "no action": ({"USER_ACTION": None}, "USER_ACTION is missing"),
            "no user": ({"USER_ID": ""}, "USER_ID is missing"),
            "a username": ({"USER_ID": "alice"}, "USER_ID is malformed"),
            "a path behind the id": (
                {"USER_ID": f"{USER}/groups"},
                "USER_ID is malformed",
            ),
            "two ids": ({"USER_ID": f"{USER}\n{USER}"}, "USER_ID is malformed"),
        }
        for case, (survey, refusal) in cases.items():
            with self.subTest(case):
                done = self.task.run("user.sh", {**ERASE, **survey})
                self.assertEqual(self.task.names(), [])
                self.assertIn(f"user.sh: {refusal}", done.stderr)
                self.assertEqual(done.returncode, 2, done.stderr)

    def test_the_client_secret_reaches_the_helper_in_a_private_file_only(self):
        self.task.stand_in(
            "user.py",
            'stat -c %a "${KC_CLIENT_SECRET_FILE}"\ncat "${KC_CLIENT_SECRET_FILE}"\n',
        )
        done = self.task.run("user.sh", ERASE)
        self.assertEqual(done.stdout.split(), ["600", SECRET], done.stderr)
        self.assertEqual(holders(self.task.call("user.py"), SECRET), [])

    def test_a_task_without_the_client_secret_reaches_no_helper(self):
        done = self.task.run("user.sh", {**ERASE, "KC_CLIENT_SECRET": ""})
        self.assertEqual(self.task.names(), [])
        self.assertIn("carries no client secret", done.stderr)
        self.assertNotEqual(done.returncode, 0, done.stderr)

    def test_a_refused_or_failed_erase_keeps_its_status_and_leaves_no_secret(self):
        for status in (3, 1):
            with self.subTest(status=status):
                self.task.stand_in("user.py", f"exit {status}\n")
                done = self.task.run("user.sh", ERASE)
                self.assertEqual(done.returncode, status, done.stderr)
                self.assertEqual(self.task.left_behind(), [])

    def test_the_erase_helper_of_the_core_tree_starts_with_its_imports(self):
        real = RecordedTask(self, ())
        done = real.run("user.sh", {**ERASE, "INFINITO_SRC_DIR": str(PROJECT_ROOT)})
        self.assertEqual(done.stderr, "user.py: failed 'KC_URL'\n")


if __name__ == "__main__":
    unittest.main()
