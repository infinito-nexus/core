# covers: roles/web-app-wordpress/tasks/utils/core/hold.yml
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import run_plays, write_inventory
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-wordpress"
PROGRAMS = Path(__file__).parent / "fixtures/updater_hold"
SENT = ("php/hold_updater.php", "php/core_versions.php")
MORE_THAN_A_PIPE_HOLDS = "\n// " + "-" * 2**17


class TestTheHoldBeforeTheContainerSwap(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.image, self.site = self.work / "image", self.work / "site"
        role = self.work / "roles/web-app-wordpress"
        shutil.copytree(ROLE / "files", role / "files")
        shutil.copytree(ROLE / "tasks/utils/core", role / "tasks/utils/core")
        for name in SENT:
            with (role / "files" / name).open("a", encoding="utf-8") as program:
                program.write(MORE_THAN_A_PIPE_HOLDS)
        hold = role / "tasks/utils/core/hold.yml"
        tasks = load_yaml_any(hold)
        (wait,) = (task for task in tasks[-1]["block"] if "retries" in task)
        wait.update(retries=2, delay=0)
        dump_yaml(hold, tasks)
        dump_yaml(
            role / ROLE_FILE_TASKS_MAIN, [{"include_tasks": "utils/core/hold.yml"}]
        )
        for source in PROGRAMS.glob("*.sh"):
            program = self.work / "bin" / source.stem
            program.parent.mkdir(exist_ok=True)
            shutil.copy(source, program)
            program.chmod(0o755)
        self._core(self.image, "7.1.4", "added.php")
        write_inventory(self.work, {}, {"host": {}})

    def _core(self, root: Path, version: str, *files: str) -> None:
        (root / "wp-includes").mkdir(parents=True)
        (root / "wp-includes/version.php").write_text(version)
        for name in files:
            (root / "wp-includes" / name).touch()

    def _deploy(
        self, busy_for: int, finishes_as: str, breaks_with: str
    ) -> tuple[bool, str]:
        play = {
            "hosts": "host",
            "gather_facts": False,
            "tasks": [
                {"name": "Hold", "include_role": {"name": "web-app-wordpress"}},
                {"name": "Swap", "ansible.builtin.debug": {"msg": "SWAPPED"}},
            ],
        }
        return run_plays(
            self.work,
            [play],
            {
                "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
                "WORDPRESS_USER": "www-data",
                "WORDPRESS_DOCKER_IMAGE_CORE_PATH": str(self.image),
                "WORDPRESS_DOCKER_HTML_PATH": str(self.site),
            },
            PATH=f"{self.work / 'bin'}:{os.environ['PATH']}",
            SITE=str(self.site),
            BUSY_FOR=str(busy_for),
            FINISHES_AS=finishes_as,
            BREAKS_WITH=breaks_with,
        )

    def _asked(self) -> int:
        asked = self.work / "asked"
        if not asked.exists():
            return 0
        return len(asked.read_text().splitlines())  # nocheck: cache-read tempdir

    def test_a_running_update_is_waited_for(self):
        self._core(self.site, "7.1.4", "added.php")
        green, output = self._deploy(busy_for=1, finishes_as="", breaks_with="")
        self.assertTrue(green, output)
        self.assertIn("SWAPPED", output)
        self.assertEqual(self._asked(), 2)

    def test_a_killed_update_is_repaired_and_does_not_block_the_deploy(self):
        self._core(self.site, "7.1.4")
        green, output = self._deploy(busy_for=0, finishes_as="", breaks_with="")
        self.assertTrue(green, output)
        self.assertIn("SWAPPED", output)
        self.assertGreater(self._asked(), 1)
        self.assertTrue((self.site / "wp-includes/added.php").exists(), output)

    def test_an_update_that_finished_but_kept_its_lock_is_not_taken_back(self):
        self._core(self.site, "7.1.4")
        green, output = self._deploy(busy_for=9, finishes_as="7.2", breaks_with="")
        self.assertTrue(green, output)
        self.assertIn("SWAPPED", output)
        self.assertFalse((self.site / "wp-includes/added.php").exists(), output)

    def test_a_core_copy_of_an_earlier_deploy_is_finished_first(self):
        self._core(self.site, "7.0")
        green, output = self._deploy(busy_for=0, finishes_as="", breaks_with="")
        self.assertTrue(green, output)
        self.assertTrue((self.site / "wp-includes/added.php").exists(), output)
        self.assertEqual(self._asked(), 1)

    def _refused(self, message: str) -> None:
        self._core(self.site, "7.1.4")
        green, output = self._deploy(busy_for=0, finishes_as="", breaks_with=message)
        self.assertTrue(green, output)
        self.assertEqual(self._asked(), 1)
        self.assertFalse((self.site / "wp-includes/added.php").exists(), output)

    def test_a_site_without_a_database_is_neither_waited_for_nor_copied(self):
        self._refused("Error: Error establishing a database connection.")

    def test_a_site_that_is_not_installed_is_neither_waited_for_nor_copied(self):
        self._refused("Error: The site you have requested is not installed.")

    def test_a_first_install_has_nothing_to_hold(self):
        green, output = self._deploy(busy_for=0, finishes_as="", breaks_with="")
        self.assertTrue(green, output)
        self.assertIn("SWAPPED", output)
        self.assertEqual(self._asked(), 0)


if __name__ == "__main__":
    unittest.main()
