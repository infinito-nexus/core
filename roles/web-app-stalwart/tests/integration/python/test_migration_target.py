# covers: roles/web-app-stalwart/tasks/store_guard/stage_migration.yml
"""The migration signs in to PostgreSQL the way the running Stalwart does.

A deploy may bring a new database password, and PostgreSQL learns it only after
the store guard, so a target configuration with the new one is refused.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

STAGE = PROJECT_ROOT / "roles/web-app-stalwart/tasks/store_guard/stage_migration.yml"
RUNNING = {
    "@type": "PostgreSql",
    "host": "postgres",
    "port": 5432,
    "database": "stalwart",
    "authUsername": "stalwart",
    "authSecret": {"@type": "Value", "secret": "the-password-postgresql-knows"},
    "poolMaxConnections": 10,
}


def _steps_up_to_the_target_configuration() -> list[dict]:
    steps = []
    for task in load_yaml_any(str(STAGE)):
        steps.append(task)
        if "STALWART_MIGRATE_TARGET_CONFIG" in task.get("stack_host_copy", {}).get(
            "dest", ""
        ):
            return steps
    raise AssertionError(f"{STAGE} writes no target configuration")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMigrationTarget(unittest.TestCase):
    def test_the_target_differs_from_the_running_store_only_in_the_database(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            running = root / "config.json"
            running.write_text(json.dumps(RUNNING), encoding="utf-8")
            target = root / "migrate" / "target" / "config.json"
            run = play_with_fake_container(
                root,
                Path("/bin/true"),
                _steps_up_to_the_target_configuration(),
                {
                    "STACK_HOST": "localhost",
                    "IS_STACK_HOST": True,
                    "MASK_CREDENTIALS_IN_LOGS": True,
                    "STALWART_CONFIG_FILE": str(running),
                    "STALWART_MIGRATE_DIR": str(root / "migrate"),
                    "STALWART_MIGRATE_TARGET_CONFIG": str(target),
                    "STALWART_MIGRATE_TARGET_DATABASE": "stalwart_v1",
                },
            )
            self.assertEqual(run["rc"], 0, run["output"])
            written = json.loads(target.read_text())  # nocheck: cache-read tempdir
            mode = target.stat().st_mode & 0o777

        self.assertEqual(written, {**RUNNING, "database": "stalwart_v1"})
        self.assertEqual(mode, 0o600)
        self.assertNotIn(RUNNING["authSecret"]["secret"], run["output"])


if __name__ == "__main__":
    unittest.main()
