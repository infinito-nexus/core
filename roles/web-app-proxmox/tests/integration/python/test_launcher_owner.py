# covers: roles/web-app-proxmox/tasks/flavors/vm/owner.yml roles/web-app-proxmox/vars/main.yml roles/svc-bkp-volume-2-local/lookup_plugins/backup_volume.py
"""An update hands the volumes of an existing guest to the user of the launcher.

Only root may give a file away, so the tests about the owner run the real tasks
in check mode, and the test about the shutdown runs them for the own user. The
stand-in for the engine knows the volumes that lie below one directory.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / "web-app-proxmox"
TASKS = ROLE / "tasks/flavors/vm/owner.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
ENGINE = Path(__file__).with_name("fixtures") / "owner" / "container.sh"
LAUNCHER = "launcher"

_SPEC = importlib.util.spec_from_file_location(
    "proxmox_deployed_volumes",
    ROLES / "svc-bkp-volume-2-local/lookup_plugins/backup_volume.py",
)
_VOLUMES = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_VOLUMES)


def deployed(semantic_name: str) -> str:
    """Args:
        semantic_name: the key of the volume in ``meta/volumes.yml``.

    Returns:
        The name the engine knows the volume by.
    """
    declared = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES), default_if_missing={})
    return _VOLUMES.deployed_volume_name(
        ROLE.name, semantic_name, declared[semantic_name]
    )


GUEST, BASE = deployed("proxmox_guest"), deployed("proxmox_guest_base")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestLauncherOwner(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.volumes = self.root / "volumes"
        self.volumes.mkdir()
        self.calls = self.root / "calls"
        self.calls.touch()
        engine = self.root / "bin" / "container"
        engine.parent.mkdir()
        engine.write_text(read_text(str(ENGINE)))
        engine.chmod(0o755)
        play = {
            "hosts": "localhost",
            "gather_facts": False,
            "tasks": [{"ansible.builtin.include_tasks": str(TASKS)}],
            "handlers": [
                {
                    "name": "compose-up",
                    "ansible.builtin.command": {"argv": ["container", "up", LAUNCHER]},
                    "changed_when": False,
                }
            ],
        }
        dump_yaml(self.root / "play.yml", [play])

    def _volume(self, name: str) -> None:
        folder = self.volumes / name
        folder.mkdir()
        (folder / "overlay.qcow2").write_text("disk")

    def _run(
        self,
        user: int,
        *options: str,
        running_user: str = "",
        engine_down: str = "",
    ) -> tuple[int, int]:
        """
        Args:
            user: the number of the launcher.
            options: further options of ansible-playbook.
            running_user: the user of the launcher that still runs.
            engine_down: first word of the calls the engine does not answer.

        Returns:
            The exit code, and how many tasks changed something.
        """
        role_vars = load_yaml_any(
            str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={}
        )
        variables = {
            "entity_name": "proxmox",
            "PROXMOX_CONTAINER_ADDRESS": LAUNCHER,
            "PROXMOX_LAUNCHER_ID": user,
            "PROXMOX_LAUNCHER_VOLUMES": role_vars["PROXMOX_LAUNCHER_VOLUMES"],
            "ansible_connection": "local",
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
        }
        done = subprocess.run(
            [
                str(PLAYBOOK),
                *options,
                "-i",
                "localhost,",
                str(self.root / "play.yml"),
                "-e",
                json.dumps(variables),
            ],
            cwd=PROJECT_ROOT,
            env={
                **os.environ,
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "VOLUMES": str(self.volumes),
                "CALLS": str(self.calls),
                "RUNNING_USER": running_user,
                "ENGINE_DOWN": engine_down,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(self.root / "home"),
                "ANSIBLE_LOCAL_TEMP": str(self.root / "local"),
                "ANSIBLE_REMOTE_TEMP": str(self.root / "remote"),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_STDOUT_CALLBACK": "ansible.builtin.default",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        changed = re.search(r"^localhost .*\bchanged=(\d+)", done.stdout, re.MULTILINE)
        self.assertIsNotNone(changed, done.stdout + done.stderr)
        return done.returncode, int(changed[1])

    def _calls(self) -> list[str]:
        return self.calls.read_text().splitlines()  # nocheck: cache-read  stub call log

    def test_the_disk_of_another_number_is_handed_over(self) -> None:
        self._volume(GUEST)
        self.assertEqual((0, 1), self._run(os.getuid() + 1, "--check"))

    def test_the_base_of_another_number_is_handed_over(self) -> None:
        self._volume(BASE)
        self.assertEqual((0, 1), self._run(os.getuid() + 1, "--check"))

    def test_volumes_of_the_launcher_stay_as_they_are(self) -> None:
        self._volume(GUEST)
        self._volume(BASE)
        self.assertEqual((0, 0), self._run(os.getuid(), "--check"))

    def test_a_first_deploy_has_no_volume_yet(self) -> None:
        self.assertEqual((0, 0), self._run(os.getuid() + 1, "--check"))

    def test_a_guest_of_another_number_shuts_down_before_the_handover(self) -> None:
        self._volume(GUEST)
        self._volume(BASE)
        self.assertEqual((0, 1), self._run(os.getuid(), running_user="10279:10279"))
        self.assertEqual(
            [
                f"stop {LAUNCHER}",
                f"volume {GUEST}",
                f"volume {BASE}",
                f"up {LAUNCHER}",
            ],
            self._calls(),
        )

    def test_a_guest_of_the_launcher_keeps_running(self) -> None:
        self._volume(GUEST)
        me = os.getuid()
        self.assertEqual((0, 0), self._run(me, running_user=f"{me}:{me}"))
        self.assertEqual([f"volume {GUEST}", f"volume {BASE}"], self._calls())

    def test_an_engine_that_does_not_answer_stops_the_deploy(self) -> None:
        self._volume(GUEST)
        for call in ("inspect", "volume"):
            with self.subTest(call=call):
                code, changed = self._run(os.getuid() + 1, "--check", engine_down=call)
                self.assertNotEqual(0, code)
                self.assertEqual(0, changed)


if __name__ == "__main__":
    unittest.main()
