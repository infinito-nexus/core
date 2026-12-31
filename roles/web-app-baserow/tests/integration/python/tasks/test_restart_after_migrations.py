# covers: roles/web-app-baserow/tasks/01_manager_ops.yml roles/web-app-baserow/vars/main.yml group_vars/all/18_swarm.yml plugins/** utils/** roles/web-app-dashboard/tests/integration/python/tasks/** roles/web-app-baserow/tests/integration/python/tasks/fixtures/**
from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES, SWARM

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-app-baserow"
RUN = "ansible.builtin.command"
TOOLS = Path(__file__).parent / "fixtures"
CLUSTER = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/18_swarm.yml"))[
    "IS_CLUSTER_MODE"
]


def _restarts(mode: str, changed: bool) -> list[str]:
    """
    Args:
        mode: the deployment mode.
        changed: whether the migrations changed the database.

    Returns:
        What the role asks of the container program after the migrations.
    """
    [after] = [
        task
        for task in load_yaml_any(
            str(PROJECT_ROOT / "roles" / ROLE / "tasks/01_manager_ops.yml")
        )
        if task.get("when") == "baserow_migrate_result.changed"
    ]
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder, "container.log")
        log.touch()
        restart = {
            **after,
            "block": [task for task in after["block"] if RUN in task],
            "environment": {
                "CONTAINER_LOG": str(log),
                "PATH": f"{TOOLS}{os.pathsep}{os.environ['PATH']}",
            },
        }
        given = {
            "applications": {ROLE: {}},
            "IS_CLUSTER_MODE": CLUSTER,
            "BASEROW_LOCAL_CID": "baserow",
            "BASEROW_SERVICE_NAME": "baserow",
            "TIMEOUT_FACTOR": 1,
            "baserow_migrate_result": {"changed": changed},
        }
        ended = _play.outcome(ROLE, [restart], mode, "baserow", given, "application_id")
        if ended != ROLE:
            raise AssertionError(ended)
        return read_text(str(log)).splitlines()


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestRestartAfterMigrations(unittest.TestCase):
    def test_every_mode_restarts_baserow_once_after_a_migration(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                [asked] = _restarts(mode, changed=True)
                self.assertRegex(asked, r"^(restart|service update .*--force) ")
                self.assertTrue(asked.split()[-1].startswith("baserow"), asked)

    def test_a_database_without_changes_restarts_nothing(self) -> None:
        self.assertEqual([], _restarts(KUBERNETES, changed=False))


if __name__ == "__main__":
    unittest.main()
