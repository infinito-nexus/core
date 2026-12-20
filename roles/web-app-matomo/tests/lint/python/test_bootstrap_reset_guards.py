import importlib
import unittest

_unit = importlib.import_module(
    "roles.web-app-matomo.tests.unit.python.test_bootstrap_reset_guards"
)
ROLE = _unit.ROLE
ATTEMPT_FILES = _unit.ATTEMPT_FILES
_tasks = _unit._tasks
RESET_STATE = ROLE / "tasks" / "utils" / "reset_state.yml"


class TestResetStateSafety(unittest.TestCase):
    def setUp(self):
        self.tasks = _tasks(RESET_STATE)

    def test_the_reset_carries_no_gate_of_its_own(self):
        for task in self.tasks:
            self.assertNotIn("when", task)

    def test_the_drop_lives_in_the_shared_reset_only(self):  # nocheck: test.text-presence -- placement lint over the parsed reset and attempt tasks  # fmt: skip
        self.assertTrue(any("reset_database.php" in str(t) for t in self.tasks))
        for flavor, path in ATTEMPT_FILES.items():
            with self.subTest(flavor=flavor):
                for task in _tasks(path):
                    self.assertNotIn("reset_database.php", str(task))


if __name__ == "__main__":
    unittest.main()
