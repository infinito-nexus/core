# covers: roles/web-app-gitlab/tasks/00_core.yml
# covers: roles/web-app-gitlab/tasks/utils/background_migrations.yml
# covers: roles/web-app-gitlab/files/sql/select/unfinished-background-migrations.sql
# covers: roles/web-app-gitlab/tests/integration/python/fixtures/_installed_gitlab.py
# covers: library/database_query.py
"""An old GitLab that still rewrites its data is not replaced by a newer one.

GitLab asks for every batched background migration to be finished before an
upgrade: https://docs.gitlab.com/update/background_migrations/. The first steps
of the shipped role run in real Ansible up to the point where the new stack
would start, against a stand-in ``container`` that answers the shipped query
from a real table.
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-gitlab"
CONTAINER = Path(__file__).parent / "fixtures" / "_installed_gitlab.py"
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
IMAGE = SERVICES["webservice"]["image"]
VERSION = SERVICES["webservice"]["version"]
OLDER = "v0.0.1"
DIGEST = f"sha256:{'0' * 64}"
STARTED = "the new stack starts"
PAUSED, ACTIVE, FINISHED, FAILED, FINALIZING, FINALIZED = 0, 1, 3, 4, 5, 6


def _steps_before_the_stack() -> list[dict]:
    """Returns:
    The tasks of the role from its once flag up to the first include of ``svc-stack``.
    """
    steps = []
    for task in load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))[1:]:
        if "include_role" in task:
            break
        steps.append(task)
    return [
        {**step, "include_tasks": str(ROLE / "tasks" / step["include_tasks"])}
        for step in steps
    ]


def _deploy(
    installed: str,
    migrations: list[tuple[str, int]] | None,
    compose: bool = True,
    version: str = VERSION,
) -> tuple[int, str]:
    """Args:
        installed: image of the GitLab on the host, empty on a first installation.
        migrations: job name and status of each row, None without a migrated schema.
        compose: False for a swarm.
        version: the version the deploy brings.

    Returns:
        The exit code and the output of the play.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "container").write_text(installed if compose else "", encoding="utf-8")
        (root / "service").write_text("" if compose else installed, encoding="utf-8")
        with sqlite3.connect(root / "gitlab.db") as database:
            if migrations is not None:
                database.execute(
                    "CREATE TABLE batched_background_migrations"
                    " (id INTEGER PRIMARY KEY, job_class_name, table_name, status)"
                )
                database.executemany(
                    "INSERT INTO batched_background_migrations"
                    " (job_class_name, table_name, status) VALUES (?, 'notes', ?)",
                    migrations,
                )
        run = play_with_fake_container(
            root,
            CONTAINER,
            [*_steps_before_the_stack(), {"ansible.builtin.debug": {"msg": STARTED}}],
            {
                "application_id": "web-app-gitlab",
                "GITLAB_WEBSERVICE_ADDRESS": "gitlab-webservice",
                "GITLAB_WEBSERVICE_SERVICE": "gitlab_webservice",
                "GITLAB_VERSION": version,
                "GITLAB_DATABASE": {
                    "type": "postgres",
                    "container": "postgres",
                    "username": "gitlab",
                    "name": "gitlab",
                    "password": "stub",
                },
                "IS_COMPOSE_MODE": compose,
                "IS_KUBERNETES_MODE": False,
                "IS_SWARM_MODE": not compose,
                "STACK_HOST": "localhost",
                "role_path": str(ROLE),
            },
        )
    return run["rc"], run["output"]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestBackgroundMigrations(unittest.TestCase):
    def test_an_unfinished_migration_stops_the_upgrade_and_is_named(self) -> None:
        rows = [
            ("BackfillDone", FINISHED),
            ("BackfillClosed", FINALIZED),
            ("BackfillWaiting", PAUSED),
            ("BackfillRunning", ACTIVE),
            ("BackfillBroken", FAILED),
            ("BackfillEnding", FINALIZING),
        ]
        code, output = _deploy(f"{IMAGE}:{OLDER}", rows)

        self.assertNotEqual(code, 0, output)
        self.assertNotIn(STARTED, output)
        self.assertNotIn("BackfillDone", output)
        self.assertNotIn("BackfillClosed", output)
        for job, state in (
            ("BackfillWaiting", "paused"),
            ("BackfillRunning", "active"),
            ("BackfillBroken", "failed"),
            ("BackfillEnding", "finalizing"),
        ):
            self.assertRegex(output, rf"{job}\s+on\s+notes\s+\({state}\)")

    def test_finished_migrations_let_the_upgrade_through(self) -> None:
        code, output = _deploy(
            f"{IMAGE}:{OLDER}", [("BackfillDone", FINISHED), ("Closed", FINALIZED)]
        )

        self.assertEqual(code, 0, output)
        self.assertIn(STARTED, output)
        self.assertRegex(output, r"localhost\s+: ok=\d+\s+changed=0\s")

    def test_the_migrations_of_the_deployed_version_never_stop_a_second_deploy(
        self,
    ) -> None:
        for image, version in (
            (f"{IMAGE}:{VERSION}", VERSION),
            (f"mirror.example/{IMAGE}:{VERSION}", VERSION),
            (f"{IMAGE}@{DIGEST}", DIGEST),
        ):
            with self.subTest(image=image):
                code, output = _deploy(
                    image, [("BackfillRunning", ACTIVE)], version=version
                )

                self.assertEqual(code, 0, output)
                self.assertIn(STARTED, output)

    def test_a_host_without_gitlab_data_installs(self) -> None:
        for installed in ("", f"{IMAGE}:{OLDER}"):
            with self.subTest(installed=installed):
                code, output = _deploy(installed, None)

                self.assertEqual(code, 0, output)
                self.assertIn(STARTED, output)

    def test_a_swarm_is_checked_the_same_way(self) -> None:
        for installed, stops in (
            (f"{IMAGE}:{OLDER}@{DIGEST}", True),
            (f"{IMAGE}:{VERSION}@{DIGEST}", False),
            ("", False),
        ):
            with self.subTest(installed=installed):
                code, output = _deploy(
                    installed, [("BackfillRunning", ACTIVE)], compose=False
                )

                self.assertEqual(code != 0, stops, output)
                self.assertEqual(STARTED not in output, stops, output)


if __name__ == "__main__":
    unittest.main()
