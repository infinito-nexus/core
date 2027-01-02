# covers: roles/sys-svc-compose/tasks/utils/post_deploy.yml roles/sys-svc-compose/files/shell/database_ready.sh roles/svc-db-mariadb/meta/services.yml roles/svc-db-postgres/meta/services.yml
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import read_text

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/post_deploy.yml"
FIXTURES = Path(__file__).parent / "fixtures" / "database"
APPS = {"mariadb": "web-app-matomo", "postgres": "web-app-taiga"}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheWaitForADatabase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "roles").symlink_to(PROJECT_ROOT / "roles")
        self.clock = self.root / "clock-bin"
        self.clock.mkdir()
        for name in ("date", "sleep"):
            (self.clock / name).symlink_to(FIXTURES / "clock.sh")
        (self.root / "clock").write_text("0\n", encoding="utf-8")

    def deploy(
        self,
        *states: str,
        engine: str = "mariadb",
        application_id: str = "",
        shared: bool = True,
        limit: int | None = None,
    ) -> tuple[dict[str, Any], int]:
        """Args:
            states: the states of the container, see its stand-in.
            engine: the database of the deployed role.
            application_id: the deployed role, empty for an application.
            shared: whether other roles use the same server.
            limit: what the inventory sets as longest start, None to leave it.

        Returns:
            The run of the tasks after a deploy, and the seconds it waited by
            the clock of the stand-in.
        """
        (self.root / "states").write_text("\n".join(states) + "\n", encoding="utf-8")
        role = application_id or APPS[engine]
        applications = {
            role: {"services": {engine: {"enabled": True, "shared": shared}}}
        }
        if limit is not None:
            server = {"upgrade": {"switch_seconds": limit}}
            applications[f"svc-db-{engine}"] = {"services": {engine: server}}
        run = play_with_fake_container(
            self.root,
            FIXTURES / "container.sh",
            [
                {
                    "block": [{"ansible.builtin.include_tasks": str(TASKS)}],
                    "environment": {
                        "PATH": os.pathsep.join(
                            (
                                str(self.clock),
                                str(self.root / "bin"),
                                os.environ["PATH"],
                            )
                        )
                    },
                }
            ],
            {
                "application_id": role,
                "DEPLOYMENT_MODE": "compose",
                "DIR_COMPOSITIONS": f"{self.root}/compose/",
                "MASK_CREDENTIALS_IN_LOGS": True,
                "applications": applications,
            },
        )
        return run, int(read_text(str(self.root / "clock")))

    def test_an_application_waits_for_the_upgrade_of_the_shared_mariadb(self) -> None:
        run, seconds = self.deploy("157 running starting 0", "1 running healthy 0")
        self.assertEqual((0, 314), (run["rc"], seconds), run["output"])
        self.assertEqual({"mariadb"}, {call[-1] for call in run["calls"]})

    def test_the_update_of_the_mariadb_itself_waits_too(self) -> None:
        run, seconds = self.deploy(
            "157 running starting 0",
            "1 running healthy 0",
            application_id="svc-db-mariadb",
        )
        self.assertEqual((0, 314), (run["rc"], seconds), run["output"])

    def test_an_unhealthy_database_stops_the_deploy_at_once(self) -> None:
        run, seconds = self.deploy("5 running starting 0", "1 running unhealthy 0")
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertEqual(10, seconds)
        self.assertIn("The database mariadb is unhealthy.", run["output"])

    def assert_stops_at(self, limit: int, engine: str) -> None:
        """Args:
        limit: the longest start the inventory sets for the engine.
        engine: the database of an application of its own.
        """
        run, seconds = self.deploy(
            "1 running starting 0", engine=engine, shared=False, limit=limit
        )
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertEqual(limit, seconds, run["output"])
        container = f"{APPS[engine].removeprefix('web-app-')}-database"
        self.assertEqual({container}, {call[-1] for call in run["calls"]})

    def test_a_mariadb_gets_the_time_its_role_names(self) -> None:
        self.assert_stops_at(40, "mariadb")

    def test_a_postgresql_gets_the_time_its_role_names(self) -> None:
        self.assert_stops_at(60, "postgres")


if __name__ == "__main__":
    unittest.main()
