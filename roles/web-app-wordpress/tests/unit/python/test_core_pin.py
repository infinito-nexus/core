from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/web-app-wordpress/tasks"
COPY_SCRIPT = PROJECT_ROOT / "roles/web-app-wordpress/files/shell/core/copy.sh"
UPGRADED = (
    "Success: WordPress database upgraded successfully from db version 58975 to 60717."
)
CURRENT = "Success: WordPress database already at latest db version 60717."


def _tasks(name: str) -> list[dict]:
    tasks = load_yaml_any(str(TASKS / name), default_if_missing=[])
    return [inner for task in tasks for inner in task.get("block", [task])]


def _guarded_by(tasks: list[dict], register: str) -> dict:
    return next(task for task in tasks if register in str(task.get("when", "")))


def _holds(expression: str, **variables) -> bool:
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.evaluate_conditional(trust_as_template(expression))


class TestTheVolumeCoreFollowsTheImagePin(unittest.TestCase):
    def setUp(self):
        self.copy = _guarded_by(
            _tasks("utils/core/sync.yml"), "wordpress_core_versions"
        )
        self.lock = _guarded_by(_tasks("02_install.yml"), "wordpress_auto_update_core")

    def _copies(self, image: str, volume: str, operator: str) -> bool:
        return _holds(
            self.copy["when"],
            wordpress_core_copied_when_image_is=operator,
            wordpress_core_versions={"stdout_lines": [image, volume]},
        )

    def test_a_newer_image_core_is_copied(self):
        self.assertTrue(self._copies("7.2.1", "7.2", ">"))
        self.assertTrue(self._copies("7.10", "7.9.2", ">"))

    def test_an_equal_or_newer_volume_core_stays(self):
        self.assertFalse(self._copies("7.2", "7.2", ">"))
        self.assertFalse(self._copies("7.1.5", "7.2", ">"))

    def test_a_restore_copies_an_equal_core_and_never_goes_back(self):
        self.assertTrue(self._copies("7.2", "7.2", ">="))
        self.assertFalse(self._copies("7.1.5", "7.2", ">="))

    def test_background_core_updates_are_written_off_until_false(self):
        for stdout, writes in (
            ("false", False),
            ("true", True),
            ("", True),
            ('"minor"', True),
        ):
            with self.subTest(stdout=stdout):
                self.assertEqual(
                    _holds(
                        self.lock["when"],
                        wordpress_auto_update_core={"stdout": stdout},
                    ),
                    writes,
                )


class TestTheSchemaUpdateReport(unittest.TestCase):
    def setUp(self):
        self.update = next(
            task
            for task in _tasks("07_manager_ops.yml")
            if task.get("register") == "wordpress_update_db"
        )

    def _judged(self, rc: int, stdout: str, stderr: str) -> tuple[bool, bool]:
        result = {"rc": rc, "stdout": stdout, "stderr": stderr}
        return (
            _holds(self.update["changed_when"], wordpress_update_db=result),
            _holds(self.update["failed_when"], wordpress_update_db=result),
        )

    def test_an_upgrade_reports_changed(self):
        self.assertEqual(self._judged(0, UPGRADED, ""), (True, False))

    def test_a_current_schema_reports_unchanged(self):
        self.assertEqual(self._judged(0, CURRENT, ""), (False, False))

    def test_a_network_upgrade_reports_changed(self):
        stdout = (
            UPGRADED.removeprefix("Success: ").rstrip(".")
            + " on example.org/\nSuccess: WordPress database upgraded on 1/1 sites."
        )
        self.assertEqual(self._judged(0, stdout, ""), (True, False))

    def test_a_site_the_network_run_could_not_upgrade_fails(self):
        _, failed = self._judged(
            0,
            "Success: WordPress database upgraded on 0/1 sites.",
            "Warning: Database failed to upgrade on example.org/",
        )
        self.assertTrue(failed)

    def test_a_failing_command_fails(self):
        _, failed = self._judged(
            1, "", "Error: This does not seem to be a WordPress installation."
        )
        self.assertTrue(failed)


if __name__ == "__main__":
    unittest.main()
