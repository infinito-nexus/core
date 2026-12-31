# covers: roles/sys-svc-rdbms/templates/services/postgres.yml.j2
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any

from ._dedicated import FAKE_CONTAINER, DedicatedCase

TEMPLATE = PROJECT_ROOT / "roles/sys-svc-rdbms/templates/services/postgres.yml.j2"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheTimeAnOwnPostgresqlGetsToStop(DedicatedCase, unittest.TestCase):
    stop_seconds = 45

    def service(self, mode: str) -> dict[str, Any]:
        """Args:
            mode: the deployment mode the stack is rendered for.

        Returns:
            The service of the database.
        """
        run = Path(tempfile.mkdtemp(prefix="run-", dir=self.base))
        (run / "roles").symlink_to(PROJECT_ROOT / "roles")
        (run / "state").symlink_to(self.base)
        rendered = run / "services.yml"
        done = play_with_fake_container(
            run,
            FAKE_CONTAINER,
            [
                {
                    "ansible.builtin.template": {
                        "src": str(TEMPLATE),
                        "dest": str(rendered),
                        "mode": "0600",
                    }
                }
            ],
            {
                **self.variables(False),
                "DEPLOYMENT_MODE": mode,
                "compose_mode": mode,
                "DOCKER_LOG_LABEL": "application",
                "dedicated_postgres_majors": {},
                "dedicated_postgres_nodes": {},
            },
        )
        self.assertEqual(0, done["rc"], done["output"])
        (service,) = load_yaml_any(rendered).values()
        return service

    def test_a_swarm_waits_as_long_as_the_move_does(self) -> None:
        self.assertEqual("45s", self.service("swarm").get("stop_grace_period"))

    def test_a_compose_stack_is_not_started_anew_for_it(self) -> None:
        self.assertNotIn("stop_grace_period", self.service("compose"))


if __name__ == "__main__":
    unittest.main()
