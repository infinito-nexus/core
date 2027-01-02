# covers: roles/sys-svc-compose/handlers/compose.yml roles/svc-db-mariadb/meta/services.yml
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

HANDLERS = PROJECT_ROOT / "roles/sys-svc-compose/handlers/compose.yml"
FIXTURES = Path(__file__).parent / "fixtures"
APP = "web-app-matomo"
THOUSANDTHS = 2
START_SECONDS = 6


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheTimeOfTheStart(unittest.TestCase):
    def start(self, *, shared: bool) -> dict[str, Any]:
        """Args:
            shared: whether other roles use the same MariaDB.

        Returns:
            The run of the start of an application that takes as long as 50
            minutes, every time limit and wait shortened alike.
        """
        (start,) = (
            {key: value for key, value in task.items() if key != "listen"}
            for task in load_yaml_any(str(HANDLERS))
            if task.get("register") == "dc_up"
        )
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "roles").symlink_to(PROJECT_ROOT / "roles")
            (root / "compose" / "matomo").mkdir(parents=True)
            (root / "start").mkdir()
            (root / "start" / "compose").symlink_to(FIXTURES / "compose_up.sh")
            path = os.pathsep.join((str(root / "start"), os.environ["PATH"]))
            return play_with_fake_container(
                root,
                FIXTURES / "container.sh",
                [
                    {
                        "block": [start],
                        "environment": {
                            "PATH": path,
                            "STUB_UP_SECONDS": str(START_SECONDS),
                        },
                    }
                ],
                {
                    "application_id": APP,
                    "DEPLOYMENT_MODE": "compose",
                    "DIR_COMPOSITIONS": f"{root}/compose/",
                    "DOCKER_IN_CONTAINER": True,
                    "TIMEOUT_FACTOR": THOUSANDTHS / 1000,
                    "applications": {
                        APP: {
                            "services": {"mariadb": {"enabled": True, "shared": shared}}
                        }
                    },
                },
            )

    def test_a_start_outlasts_the_upgrade_of_a_mariadb_of_its_own(self) -> None:
        run = self.start(shared=False)
        self.assertEqual(0, run["rc"], run["output"])

    def test_a_start_without_a_database_of_its_own_ends_earlier(self) -> None:
        run = self.start(shared=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("Timed out", run["output"])


if __name__ == "__main__":
    unittest.main()
