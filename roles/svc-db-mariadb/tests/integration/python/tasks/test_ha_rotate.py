"""Which root password a deploy of the HA form logs in with after a rotation that broke off."""

from __future__ import annotations

import secrets
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "svc-db-mariadb"
CLIENT = ROLE / "tests/integration/python/files/fixtures/succeeding_stub.sh"
PREVIOUS = "MARIADB_HA_PREVIOUS_ROOT_CNF"


def _instance_tasks() -> list[dict[str, Any]]:
    return load_yaml_any(str(ROLE / "tasks/ha/03_instances.yml"))


def _drop_task() -> dict[str, Any]:
    """Returns: the task that ends a rotation once every instance took the password."""
    return next(
        task
        for task in _instance_tasks()
        if PREVIOUS in str(task.get("ansible.builtin.file", {}).get("path"))
    )


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestHaRotate(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.old, self.new = secrets.token_hex(8), secrets.token_hex(8)

    def _deploy(self, number: int, password: str) -> list[dict[str, Any]]:
        """Returns: the start of a deploy, which records the password it would log in with."""
        return [
            {
                "name": "Read the previous password",
                "ansible.builtin.include_tasks": str(ROLE / "tasks/ha/01_rotate.yml"),
            },
            {
                "name": "Record it",
                "ansible.builtin.copy": {
                    "content": "{{ _mariadb_previous_root_pwd }}",
                    "dest": str(self.base / f"previous-{number}"),
                    "mode": "0600",
                },
            },
            {
                "name": "Write the option file of this deploy",
                "ansible.builtin.template": {
                    "src": str(ROLE / "templates/ha/client.cnf.j2"),
                    "dest": "{{ MARIADB_HA_ROOT_CNF_SOURCE }}",
                    "mode": "0600",
                },
                "vars": {"ha_client_user": "root", "ha_client_password": password},
            },
        ]

    def _previous(self, *tasks: dict[str, Any]) -> list[str]:
        """Returns: the recorded password of each deploy."""
        option_file = self.base / "root.cnf"
        run = play_with_fake_container(
            self.base,
            CLIENT,
            list(tasks),
            {
                "MARIADB_HA_ROOT_CNF_SOURCE": str(option_file),
                PREVIOUS: f"{option_file}.previous",
                "MASK_CREDENTIALS_IN_LOGS": True,
            },
        )
        self.assertEqual(0, run["rc"], run["output"])
        return [read_text(str(p)) for p in sorted(self.base.glob("previous-*"))]

    def test_a_deploy_after_a_broken_off_rotation_still_knows_the_old_password(
        self,
    ) -> None:
        self.assertEqual(
            ["", self.old, self.old],
            self._previous(
                *self._deploy(1, self.old),
                _drop_task(),
                *self._deploy(2, self.new),
                *self._deploy(3, self.new),
            ),
        )

    def test_an_instance_that_still_copies_gets_its_password_first(self) -> None:
        tasks = _instance_tasks()
        rotated = [
            number
            for number, task in enumerate(tasks)
            if "rotate_apply.yml" in str(task) or "05_seed.yml" in str(task)
        ]
        self.assertLess(max(rotated), tasks.index(_drop_task()))

    def test_a_finished_rotation_leaves_the_new_password(self) -> None:
        self.assertEqual(
            ["", self.old, self.new],
            self._previous(
                *self._deploy(1, self.old),
                _drop_task(),
                *self._deploy(2, self.new),
                _drop_task(),
                *self._deploy(3, self.new),
            ),
        )


if __name__ == "__main__":
    unittest.main()
