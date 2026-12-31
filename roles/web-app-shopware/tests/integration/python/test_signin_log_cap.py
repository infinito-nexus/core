from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/web-app-shopware/tasks/02_manager_ops.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
SETTING = (
    "applications.web-app-shopware.services.shopware.signin_log.field_max_bytes must be"
)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheCapOfTheDeploy(unittest.TestCase):
    def _stops(self, caps: tuple[object, ...]) -> dict[object, str]:
        """
        Args:
            caps: caps of the sign-in log, each deployed by a host of its own.

        Returns:
            the message each deploy that stops at the check of the role ends with, by cap.
        """
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        check = [
            task
            for task in load_yaml_any(str(TASKS))
            if "ansible.builtin.assert" in task
        ]
        message = {
            "ansible.builtin.copy": {
                "content": "{{ ansible_failed_result.msg }}",
                "dest": f"{root}/{{{{ inventory_hostname }}}}.message",
                "mode": "0600",
            }
        }
        play = {
            "hosts": "all",
            "connection": "local",
            "gather_facts": False,
            "vars": {
                "application_id": "web-app-shopware",
                "ansible_python_interpreter": sys.executable,
            },
            "tasks": [{"block": check, "rescue": [message]}],
        }
        dump_yaml(root / "play.yml", [play])
        hosts = {
            f"host{number}": {"SHOPWARE_SIGNIN_LOG_FIELD_MAX_BYTES": cap}
            for number, cap in enumerate(caps)
        }
        dump_yaml(root / "hosts.yml", {"all": {"hosts": hosts}})
        done = subprocess.run(
            [str(PLAYBOOK), "-i", str(root / "hosts.yml"), str(root / "play.yml")],
            cwd=root,
            env={"PATH": os.environ["PATH"], "HOME": str(root)},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        messages = {
            cap: root / f"host{number}.message" for number, cap in enumerate(caps)
        }
        return {
            cap: read_text(str(path))
            for cap, path in messages.items()
            if path.is_file()
        }

    def test_the_deploy_stops_at_a_cap_caddy_does_not_start_with(self) -> None:
        refused = (1001, "2000", 0, -1, 256.5, "", "many", None)

        stopped = self._stops((1, 1000, *refused))

        self.assertEqual(refused, tuple(stopped))
        for cap, message in stopped.items():
            with self.subTest(cap=cap):
                self.assertTrue(message.startswith(SETTING), message)


if __name__ == "__main__":
    unittest.main()
