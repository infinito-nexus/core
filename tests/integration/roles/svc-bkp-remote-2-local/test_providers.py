# covers: ansible.cfg roles/svc-bkp-remote-2-local/vars/main.yml plugins/lookup/db_backup.py plugins/filter/swarm/backup_providers.py utils/roles/db/** utils/modes.py

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/svc-bkp-remote-2-local"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
ASKED = "DOCKER_BACKUP_REMOTE_2_LOCAL_BACKUP_PROVIDERS"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestProviders(unittest.TestCase):
    def check(self, mode: str, expected: list[str]) -> tuple[int, str]:
        """
        Args:
            mode: the deployment mode.
            expected: the addresses that are asked.

        Returns:
            The exit code of a play that compares them, and its output.
        """
        cluster = {"server-1": {"ansible_host": "192.0.2.1"}}
        play = {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
            "tasks": [{"ansible.builtin.assert": {"that": f"{ASKED} == expected"}}],
        }
        given = {
            "ansible_python_interpreter": sys.executable,
            "DEPLOYMENT_MODE": mode,
            "IS_KUBERNETES_MODE": mode == "kubernetes",
            "DIR_SCRIPTS_ROOT": "/scripts/",
            f"{ASKED}_CONFIGURED": ["elsewhere.example"],
            "expected": expected,
        }
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            dump_yaml(folder / "play.yml", [play])
            dump_yaml(folder / "given.yml", given)
            dump_yaml(
                folder / "devices.yml",
                {
                    "all": {
                        "hosts": {"localhost": {}},
                        "children": {"svc-bkp-kubernetes-2-local": {"hosts": cluster}},
                    }
                },
            )
            command = [str(PLAYBOOK), "-i", f"{folder}/devices.yml"]
            done = subprocess.run(
                [*command, f"{folder}/play.yml", "-e", f"@{folder}/given.yml"],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_HOME": f"{folder}/home",
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                check=False,
            )
        return done.returncode, done.stdout + done.stderr

    def test_a_cluster_is_asked_where_it_is_saved(self) -> None:
        for mode, expected in (
            ("compose", ["elsewhere.example"]),
            ("kubernetes", ["elsewhere.example", "192.0.2.1"]),
        ):
            with self.subTest(mode=mode):
                code, said = self.check(mode, expected)
                self.assertEqual(code, 0, said)


if __name__ == "__main__":
    unittest.main()
