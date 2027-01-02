# covers: roles/sys-svc-rdbms/templates/services/** plugins/lookup/container_deploy.py
"""Where a swarm with a sandbox node may schedule the own database of a role."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any

from ._dedicated import APP, FAKE_CONTAINER, DedicatedCase

TEMPLATES = PROJECT_ROOT / "roles/sys-svc-rdbms/templates/services"
LABEL = "kata-capable"
UNPINNED = "web-app-mediawiki"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestSandboxPlacement(DedicatedCase, unittest.TestCase):
    nfs = True

    def constraints(
        self, engine: str, *, without_sandbox: bool = False, node: str = ""
    ) -> list[str]:
        """
        Args:
            engine: postgres or mariadb.
            without_sandbox: whether the cluster has no sandbox node.
            node: the node id the data of the database is bound to.

        Returns:
            The constraints of the database in the rendered stack.
        """
        run = Path(tempfile.mkdtemp(prefix="run-", dir=self.base))
        (run / "roles").symlink_to(PROJECT_ROOT / "roles")
        (run / "state").symlink_to(self.base)
        rendered = run / "services.yml"
        variables = self.variables(False)
        if engine == "mariadb":
            variables["application_id"] = UNPINNED
            variables["applications"][UNPINNED] = {
                "services": {"mariadb": {"enabled": True, "shared": False}}
            }
            variables["applications"]["svc-db-mariadb"] = {
                "services": {"mariadb": {"image": "mariadb", "version": "12"}}
            }
        group = {"ansible.builtin.add_host": {"name": "w", "groups": "svc-virt-kata"}}
        render = {
            "ansible.builtin.template": {
                "src": str(TEMPLATES / f"{engine}.yml.j2"),
                "dest": str(rendered),
                "mode": "0600",
            }
        }
        done = play_with_fake_container(
            run,
            FAKE_CONTAINER,
            [render] if without_sandbox else [group, render],
            {
                **variables,
                "DEPLOYMENT_MODE": "swarm",
                "compose_mode": "swarm",
                "SANDBOX_NODE_LABEL": LABEL,
                "DOCKER_LOG_LABEL": "application",
                "dedicated_postgres_majors": {},
                "dedicated_postgres_nodes": {APP: node},
            },
        )
        self.assertEqual(0, done["rc"], done["output"])
        (service,) = load_yaml_any(rendered).values()
        return service["deploy"].get("placement", {}).get("constraints", [])

    def test_an_own_database_stays_off_the_sandbox_nodes(self) -> None:
        for engine in ("postgres", "mariadb"):
            with self.subTest(engine=engine):
                self.assertIn(f"node.labels.{LABEL} != true", self.constraints(engine))

    def test_a_database_bound_to_the_node_of_its_data_stays_there(self) -> None:
        self.assertEqual(self.constraints("postgres", node="id-a"), ["node.id == id-a"])

    def test_a_mariadb_is_not_moved_away_from_a_local_volume(self) -> None:
        self.nfs = False
        self.assertEqual(self.constraints("mariadb"), [])
        self.assertIn(f"node.labels.{LABEL} != true", self.constraints("postgres"))

    def test_a_cluster_without_a_sandbox_node_asks_for_no_label(self) -> None:
        self.assertEqual(
            [
                constraint
                for constraint in self.constraints("postgres", without_sandbox=True)
                if LABEL in constraint
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
