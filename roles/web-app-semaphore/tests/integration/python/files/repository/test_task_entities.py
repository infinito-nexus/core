from __future__ import annotations

import unittest

from ._recorded_task import RecordedTask

ENVIRONMENT = {
    "BAO_ROLE": "members",
    "BAO_TASK_ENTITIES_ROLE": "task-entities",
    "BAO_JWT_TOKEN_TTLS": '{"members":"4h"}',
}


class TaskEntitiesScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ("python3",))

    def test_the_prune_logs_in_with_its_own_role_instead_of_the_projects(self):
        done = self.task.run("task-entities.sh", ENVIRONMENT)
        self.assertEqual(done.returncode, 0, done.stderr)
        login = self.task.call("task_entities.py")["environment"]
        self.assertEqual(login["BAO_ROLE"], "task-entities")

    def test_the_prune_never_starts_without_its_role_or_the_token_ttls(self):
        for missing in ("BAO_TASK_ENTITIES_ROLE", "BAO_JWT_TOKEN_TTLS"):
            with self.subTest(missing):
                done = self.task.run("task-entities.sh", {**ENVIRONMENT, missing: ""})
                self.assertEqual(self.task.names(), [])
                self.assertIn(missing, done.stderr)
                self.assertNotEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
