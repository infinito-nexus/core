import importlib
import os
import shutil
import subprocess
import sys
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml

real = importlib.import_module("...files._cluster", __package__)

RESOLVE_CONTAINER = real.FIXTURES.parent / "logging_resolve_container_id_stub.sh"


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class PlayCase(real.ClusterCase):
    """Runs a task file of the role with a real ansible-playbook against the real processes."""

    def setUp(self):
        super().setUp()
        self.output = self.cluster.base / "play.log"

    def played(self):
        return self.output.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read  a live log

    def play(self, tasks_from, container, instances, environment, **variables):
        """Returns: the running play.

        Args:
            tasks_from: task file of the role, below `tasks`.
            container: script that stands in for `container`.
            instances: Redis instances of the inventory, as `db_instances` lists them.
            environment: environment of the play.
            variables: variables the caller of the task file sets.
        """
        shutil.copy(container, self.cluster.bin / "container")
        shutil.copy(RESOLVE_CONTAINER, self.cluster.bin / "resolve-container-id")
        play = self.cluster.base / "play.yml"
        dump_yaml(play, [self._play(tasks_from, instances, variables)])
        with self.output.open("w", encoding="utf-8") as output:
            run = subprocess.Popen(
                ["ansible-playbook", "-i", "localhost,", str(play)],
                cwd=str(PROJECT_ROOT),
                env={
                    **environment,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_LOCAL_TEMP": str(self.cluster.base / "ansible-local"),
                    "ANSIBLE_NOCOLOR": "1",
                    "PYTHONPATH": str(PROJECT_ROOT),
                    "RESOLVE_LOG": os.devnull,
                },
                stdout=output,
                stderr=output,
            )
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        return run

    def _play(self, tasks_from, instances, variables):
        return {
            "name": "Run a task file of the role",
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars": {
                "ansible_python_interpreter": sys.executable,
                "application_id": "svc-db-redis",
                "applications": {
                    "svc-db-redis": {"services": {"redis": {}, "sentinel": {}}}
                },
                "BIN_RESOLVE_CONTAINER_ID": str(
                    self.cluster.bin / "resolve-container-id"
                ),
                "DEPLOYMENT_MODE": "swarm",
            },
            "tasks": [
                {"name": "Render the applications once", "applications_carrier": {}},
                {
                    "name": "Name the instances and the master of this cluster",
                    "ansible.builtin.set_fact": {
                        "REDIS_HA": {"instances": instances},
                        "REDIS_HA_MASTER_NAME": real.MASTER_NAME,
                    },
                },
                {
                    "name": "Run the task file",
                    "ansible.builtin.include_role": {
                        "name": "svc-db-redis",
                        "tasks_from": tasks_from,
                    },
                    "vars": variables,
                },
            ],
        }
