# covers: roles/sys-svc-compose/tasks/main.yml roles/sys-service-loader/tasks/list_or_shoot.yml group_vars/all/06_daemons.yml
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "sys-svc-compose" / ROLE_FILE_TASKS_MAIN
DAEMONS = PROJECT_ROOT / "group_vars/all/06_daemons.yml"
PENDING = "SERVICE_LOADER_ROUTE_PENDING"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
BACKUPS = ("svc-bkp-kubernetes-2-local", "svc-bkp-volume-2-local")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestBackupRoute(unittest.TestCase):
    def routed(self, *groups: str) -> list[str]:
        """
        Args:
            groups: the groups of the host that deploys an app.

        Returns:
            The roles that the loader runs after the app.
        """
        host = {
            "ansible_connection": "local",
            "ansible_python_interpreter": sys.executable,
        }
        children = {group: {"hosts": {"one": host}} for group in ("apps", *groups)}
        routes = [
            task
            for task in load_yaml_any(str(TASKS))
            if (task.get("ansible.builtin.include_role") or {}).get("name")
            == "sys-service-loader"
        ]
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name)
        noted = {
            "content": "{{ service_loader_post_run | to_json }}",
            "dest": str(folder / "noted.json"),
            "mode": "0600",
        }
        play = {
            "hosts": "one",
            "gather_facts": False,
            "vars": {
                "service_loader_preloading": True,
                PENDING: load_yaml_any(str(DAEMONS))[PENDING],
            },
            "tasks": [
                {"ansible.builtin.set_fact": {"service_loader_post_run": []}},
                *routes,
                *routes,
                {"ansible.builtin.copy": noted},
            ],
        }
        inventory, playbook = folder / "hosts.yml", folder / "play.yml"
        dump_yaml(inventory, {"all": {"children": children}})
        dump_yaml(playbook, [play])
        done = subprocess.run(
            [str(PLAYBOOK), "-i", str(inventory), str(playbook)],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(folder / "home"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with (folder / "noted.json").open() as roles:
            return json.load(roles)

    def test_the_deploy_of_an_app_brings_the_backup_of_its_host_along(self) -> None:
        for backup in BACKUPS:
            with self.subTest(backup=backup):
                self.assertEqual(self.routed(backup), [backup])

    def test_a_host_without_a_backup_role_gets_none(self) -> None:
        self.assertEqual(self.routed(), [])


if __name__ == "__main__":
    unittest.main()
