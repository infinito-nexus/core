from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml
from utils.roles.entity.name import entity_name
from utils.roles.meta_lookup import get_role_garbage_collector

ROLE = PROJECT_ROOT / "roles" / "sys-ctl-cln-apps"
INSTALLER = ROLE / "tasks" / "utils" / "install.yml"
SHARED_SCRIPT = ROLE / "files" / "shell" / "expired_files.sh"
OWN_SCRIPT = PROJECT_ROOT / "roles/web-app-gitea/files/shell/garbage_collector.sh"
ROLES_WITH_FILES = [
    role.name
    for role in sorted((PROJECT_ROOT / "roles").glob("*-*"))
    if (get_role_garbage_collector(role) or {}).get("type") == "files"
]


def _install(application_id: str, **extra: object) -> dict:
    return {
        "name": f"Install the garbage collector of {application_id}",
        "ansible.builtin.include_tasks": str(INSTALLER),
        "vars": {
            "application_id": application_id,
            "garbage_collector_service_key": entity_name(application_id),
            "role_path": str(PROJECT_ROOT / "roles" / application_id),
            **extra,
        },
    }


class TestInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        work = Path(tempfile.mkdtemp(prefix="garbage-collector-install-"))
        cls.addClassCleanup(shutil.rmtree, work, ignore_errors=True)
        cls.manifests = work / "manifests"
        cls.manifests.mkdir()
        (work / "roles").symlink_to(PROJECT_ROOT / "roles")
        playbook = work / "play.yml"
        dump_yaml(
            playbook,
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars": {
                        "ansible_python_interpreter": sys.executable,
                        "DEPLOYMENT_MODE": "compose",
                        "DIR_GARBAGE_COLLECTOR_MANIFESTS": f"{cls.manifests}/",
                        "MASK_CREDENTIALS_IN_LOGS": False,
                    },
                    "tasks": [
                        *map(_install, ROLES_WITH_FILES),
                        _install(
                            "web-app-matrix",
                            garbage_collector_container_key="synapse",
                        ),
                        _install(
                            "web-app-gitea",
                            garbage_collector_environment={"OWN_KEY": "own value"},
                        ),
                    ],
                }
            ],
        )
        cls.result = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(playbook)],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def setUp(self) -> None:
        self.assertEqual(
            self.result.returncode, 0, self.result.stdout + self.result.stderr
        )

    def installed(self, application_id: str, key: str) -> str:
        """
        Args:
            application_id: the role whose manifest entry is read.
            key: a variable of its ``garbage_collector.env``.

        Returns:
            The value a shell gets for the key after sourcing the file, the
            way the dispatcher does.
        """
        env = self.manifests / application_id / "garbage_collector.env"
        return subprocess.run(
            ["bash", "-c", '. "$1" && printf %s "${!2}"', "bash", str(env), key],
            env={},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def script(self, application_id: str) -> str:
        return read_text(str(self.manifests / application_id / "garbage_collector.sh"))

    def test_declared_files_get_the_shared_script_with_their_age(self) -> None:
        for application_id in ROLES_WITH_FILES:
            with self.subTest(application_id=application_id):
                self.assertEqual(
                    self.script(application_id), read_text(str(SHARED_SCRIPT))
                )
                self.assertGreater(
                    int(self.installed(application_id, "GARBAGE_COLLECTOR_DAYS")), 0
                )

    def test_the_declared_paths_arrive_rendered(self) -> None:
        for application_id in ROLES_WITH_FILES:
            with self.subTest(application_id=application_id):
                paths = self.installed(application_id, "GARBAGE_COLLECTOR_PATHS")
                self.assertRegex(paths, r"^/[^\s{]+( /[^\s{]+)*$")

    def test_the_files_are_looked_for_in_the_container_that_holds_them(self) -> None:
        for application_id, container, service in (
            ("web-app-matrix", "matrix-synapse", "synapse"),
            ("web-app-pretix", "pretix", "pretix"),
        ):
            with self.subTest(application_id=application_id):
                self.assertEqual(
                    (container, service),
                    (
                        self.installed(application_id, "GARBAGE_COLLECTOR_CONTAINER"),
                        self.installed(application_id, "GARBAGE_COLLECTOR_SERVICE_KEY"),
                    ),
                )

    def test_a_role_with_its_own_script_keeps_it_and_its_environment(self) -> None:
        self.assertEqual(self.script("web-app-gitea"), read_text(str(OWN_SCRIPT)))
        self.assertEqual(self.installed("web-app-gitea", "OWN_KEY"), "own value")
        self.assertEqual(self.installed("web-app-gitea", "GARBAGE_COLLECTOR_PATHS"), "")


if __name__ == "__main__":
    unittest.main()
