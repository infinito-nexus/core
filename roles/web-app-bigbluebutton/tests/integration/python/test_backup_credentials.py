# covers: roles/web-app-bigbluebutton/** roles/svc-bkp-volume-2-local/tasks/** tasks/utils/once/** plugins/filter/** plugins/lookup/path_absolute.py utils/**
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from baudolo.databases import read_rows

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml_str, load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

ROLE = Path("roles/web-app-bigbluebutton")
NEIGHBOUR = Path("roles/web-app-neighbour")
BACKUP = Path("roles/svc-bkp-volume-2-local/tasks")
SEED = BACKUP / "03_seed-database-to-backup.yml"
READ_SEEDED = BACKUP / "05_read-seeded-databases.yml"
MANAGER_OPS = ROLE / "tasks/00_core/manager_ops.yml"
SHIPPED = (
    SEED,
    READ_SEEDED,
    Path("tasks/utils/once/flag.yml"),
    ROLE / ROLE_FILE_TASKS_MAIN,
    ROLE / ROLE_FILE_VARS_MAIN,
    ROLE / "tasks/00_core.yml",
)
OWN_ROW = ("bigbluebutton", "*", "postgres", "bbb-secret")
NEIGHBOUR_ROW = ("central", "neighbour", "neighbour", "neighbour-secret")

INSTALL_TASKS = """---
- name: Mark the backup tool as installed on this host
  ansible.builtin.set_fact:
    run_once_svc_bkp_volume_2_local_install: true
"""

NEIGHBOUR_TASKS = """---
- name: Seed the neighbour the way the shared database role does
  ansible.builtin.include_tasks: "{{ playbook_dir }}/roles/svc-bkp-volume-2-local/tasks/03_seed-database-to-backup.yml"
  vars: &neighbour
    database_consumer_id: web-app-neighbour
    database_type: mariadb
    database_instance: central
    database_host: central
    database_port: "3306"
    database_name: neighbour
    database_username: neighbour
    database_password: neighbour-secret

- name: Leave the database values of the neighbour in play scope
  ansible.builtin.set_fact: *neighbour
"""

CONFIG_LOOKUP = """from ansible.plugins.lookup import LookupBase

ANSWERS = {("web-app-bigbluebutton", "secrets.credentials.postgresql_secret"): "bbb-secret"}


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [ANSWERS[tuple(terms)]]
"""

DEBUG_LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [False]
"""

PLAYBOOK = """---
- name: Seed the backup credentials of the roles in deploy order
  hosts: localhost
  gather_facts: false
  connection: local
  tasks:
    - name: Deploy one role
      ansible.builtin.include_role:
        name: "{{ deployed }}"
      vars:
        application_id: "{{ deployed }}"
      loop: "{{ deploy_order }}"
      loop_control:
        loop_var: deployed
"""


def _shipped(path: Path) -> str:
    return read_text(str(PROJECT_ROOT / path))


def _seed_task() -> dict:
    tasks = load_yaml_any(str(PROJECT_ROOT / MANAGER_OPS))
    [task] = [task for task in tasks if SEED.name in str(task.get("include_tasks"))]
    return dict(task)


def _lay_out(workdir: Path) -> None:
    files = {path: _shipped(path) for path in SHIPPED} | {
        MANAGER_OPS: dump_yaml_str([_seed_task()]),
        NEIGHBOUR / ROLE_FILE_TASKS_MAIN: NEIGHBOUR_TASKS,
        BACKUP / "01_install.yml": INSTALL_TASKS,
        Path("lookup/config.py"): CONFIG_LOOKUP,
        Path("lookup/debug.py"): DEBUG_LOOKUP,
        Path("play.yml"): PLAYBOOK,
        Path("inventory.ini"): (
            "[svc-bkp-volume-2-local]\nlocalhost ansible_connection=local\n"
        ),
    }
    for path, text in files.items():
        (workdir / path).parent.mkdir(parents=True, exist_ok=True)
        (workdir / path).write_text(text)


def seeded_rows(deploy_order: list[str]) -> list[tuple]:
    """
    Args:
        deploy_order: the roles the play sets up, first to last.

    Returns:
        The rows baudolo reads from ``databases.csv`` after the play.

    Raises:
        RuntimeError: when ansible-playbook exits non-zero.
    """
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        _lay_out(workdir)
        csv = workdir / "databases.csv"
        extra = {
            "deploy_order": deploy_order,
            "FILE_DATABASE_SECRETS": str(csv),
            "IS_STACK_HOST": True,
            "MASK_CREDENTIALS_IN_LOGS": True,
        }
        result = subprocess.run(
            [
                "ansible-playbook",
                *("-i", "inventory.ini"),
                *("-e", json.dumps(extra)),
                "play.yml",
            ],
            cwd=tmp,
            env={
                **os.environ,
                "ANSIBLE_ROLES_PATH": str(workdir / "roles"),
                "ANSIBLE_LOOKUP_PLUGINS": f"{workdir / 'lookup'}:{PROJECT_ROOT / 'plugins/lookup'}",
                "ANSIBLE_FILTER_PLUGINS": str(PROJECT_ROOT / "plugins/filter"),
                "PYTHONPATH": str(PROJECT_ROOT),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"ansible-playbook failed\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            )
        return [
            (row.instance, row.database, row.username, row.password)
            for row in read_rows(str(csv))
        ]


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestBackupCredentials(unittest.TestCase):
    def test_a_deploy_of_the_role_alone_seeds_its_row(self) -> None:
        self.assertEqual(seeded_rows([ROLE.name]), [OWN_ROW])

    def test_a_deploy_after_a_database_role_seeds_both_rows(self) -> None:
        self.assertEqual(
            seeded_rows([NEIGHBOUR.name, ROLE.name]), [NEIGHBOUR_ROW, OWN_ROW]
        )


if __name__ == "__main__":
    unittest.main()
