# covers: ansible.cfg roles/web-app-jira/** roles/web-app-jira/tests/integration/python/** utils/** group_vars/** plugins/** roles/sys-svc-compose/tasks/utils/swarm/** roles/svc-db-postgres/**
"""The guard of Jira asks the database on the node that runs it, before the deploy."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

FIXTURES = Path(__file__).parent / "fixtures"
STACK_HOST = "m1"
HOSTS = (STACK_HOST, "m2", "m3")
CONTAINER_ID = "0123456789ab"


class Guarded(NamedTuple):
    code: int
    said: str
    calls: list[str]

    def of(self, verb: str) -> list[str]:
        """
        Args:
            verb: the first word after ``container``.

        Returns:
            Each such call, the name of its node first.
        """
        return [call for call in self.calls if call.split()[1] == verb]


class TestGuard(unittest.TestCase):
    def guard(
        self,
        mode: str,
        database: str,
        node: str,
        *,
        nodes: tuple[str, ...] = HOSTS,
        engines: tuple[str, ...] = (),
        holder: str = STACK_HOST,
    ) -> Guarded:
        """
        Args:
            mode: the deployment mode.
            database: the Swarm service of the database, or its container.
            node: the host that runs it, an empty text for none.
            nodes: the members of the Swarm in the inventory.
            engines: the hosts of the shared database, none for an own one.
            holder: the host with the volume of Jira.

        Returns:
            What the tasks of the role did, from the volume to the verdict.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            (root / "roles").symlink_to(PROJECT_ROOT / "roles")
            (root / "read").mkdir()
            for role in ("web-app-jira", "svc-db-postgres"):
                (root / "read" / role).symlink_to(PROJECT_ROOT / "roles" / role)
            (root / "bin" / "container").symlink_to(FIXTURES / "container.sh")
            for host in HOSTS:
                (root / "bin" / host).symlink_to(FIXTURES / "node.sh")
            dump_yaml(
                root / "hosts.yml",
                {
                    "all": {
                        "hosts": {
                            host: {"ansible_python_interpreter": f"{root}/bin/{host}"}
                            for host in HOSTS
                        }
                    },
                    "svc-swarm-node": {"hosts": dict.fromkeys(nodes)},
                    "svc-db-postgres": {"hosts": dict.fromkeys(engines)},
                },
            )
            guard = {"name": "web-app-jira", "tasks_from": "utils/build_guard.yml"}
            dump_yaml(
                root / "play.yml",
                [
                    {
                        "hosts": STACK_HOST,
                        "gather_facts": False,
                        "tasks": [{"ansible.builtin.include_role": guard}],
                    }
                ],
            )
            secrets = {"credentials": {"database_password": "fixture-password"}}
            variables = {
                "DEPLOYMENT_MODE": mode,
                "IS_COMPOSE_MODE": mode == "compose",
                "IS_SWARM_MODE": mode == "swarm",
                "IS_KUBERNETES_MODE": False,
                "STACK_HOST": STACK_HOST,
                "MASK_CREDENTIALS_IN_LOGS": False,
                "DIR_COMPOSITIONS": f"{root}/",
                "BIN_RESOLVE_DB_PRIMARY": "/usr/bin/resolve-db-primary",
                "applications": {"web-app-jira": {"secrets": secrets}},
                "ansible_become": False,
                "ansible_connection": "local",
            }
            calls = root / "calls.log"
            calls.touch()
            done = subprocess.run(
                [
                    *(sys.executable, str(FIXTURES / "_playbook.py")),
                    *("-i", str(root / "hosts.yml")),
                    *("-e", json.dumps(variables), str(root / "play.yml")),
                ],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                    "CALLS": str(calls),
                    "PYTHONPATH": str(PROJECT_ROOT),
                    "ROLES": str(root / "read"),
                    "HOLDER": holder,
                    "DATABASE": database,
                    "DATABASE_NODE": node,
                    "DATABASE_CONTAINER": CONTAINER_ID if mode == "swarm" else database,
                    "NODE_PYTHON": sys.executable,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_HOME": str(root / "home"),
                    "ANSIBLE_LOCAL_TEMP": str(root / "local"),
                    "ANSIBLE_REMOTE_TEMP": str(root / "remote"),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            said = " ".join((done.stdout + done.stderr).split())
            return Guarded(done.returncode, said, read_text(str(calls)).splitlines())

    def test_a_database_is_asked_where_it_runs_though_its_last_update_failed(
        self,
    ) -> None:
        for mode, database, node, engines in (
            ("compose", "jira-database", "m1", ()),
            ("compose", "postgres", "m1", ("m1",)),
            ("swarm", "jira_database", "m2", ()),
            ("swarm", "postgres_postgres", "m1", ("m1",)),
        ):
            with self.subTest(mode=mode, database=database):
                done = self.guard(mode, database, node, engines=engines)
                self.assertEqual(0, done.code, done.said)
                self.assertEqual([node], [call.split()[0] for call in done.of("exec")])
                self.assertEqual(1, len(done.of("run")))

    def test_a_database_cluster_is_asked_through_its_write_endpoint(self) -> None:
        done = self.guard("swarm", "postgres_postgres-m1", "m1", engines=HOSTS)
        self.assertEqual(0, done.code, done.said)
        (call,) = done.of("exec")
        self.assertIn(" -e PGHOST=postgres -e PGPORT=5432 ", call)

    def test_a_database_that_does_not_run_stops_the_deploy_and_is_named(self) -> None:
        for mode, database in (
            ("compose", "jira-database"),
            ("swarm", "jira_database"),
        ):
            with self.subTest(mode):
                done = self.guard(mode, database, "")
                self.assertNotEqual(0, done.code)
                self.assertIn(
                    "The version of the data in volume 'jira_data' cannot be checked: "
                    f"its database '{database}' does not run.",
                    done.said,
                )
                self.assertEqual([], done.of("run"))

    def test_a_first_deploy_asks_nothing(self) -> None:
        done = self.guard("swarm", "jira_database", "", holder="nobody")
        self.assertEqual(0, done.code, done.said)
        self.assertEqual([], done.of("exec") + done.of("run"))


if __name__ == "__main__":
    unittest.main()
