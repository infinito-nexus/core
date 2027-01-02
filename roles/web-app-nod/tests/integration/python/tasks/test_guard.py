# covers: roles/web-app-nod/tasks/utils/stack/guard.yml roles/web-app-nod/vars/main.yml plugins/lookup/tls.py
"""Runs the guard of the role on a platform with and without HTTPS."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-nod"
APP = "web-app-nod"
DOMAIN = "nod.example.test"


class TestGuard(unittest.TestCase):
    def guard(self, *, https: bool) -> subprocess.CompletedProcess[str]:
        """
        Args:
            https: whether the platform serves its apps over HTTPS.

        Returns:
            The finished play of the guard alone.
        """
        play = {
            "hosts": "localhost",
            "gather_facts": False,
            "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
            "tasks": [
                {
                    "ansible.builtin.include_tasks": str(
                        ROLE / "tasks/utils/stack/guard.yml"
                    )
                }
            ],
        }
        platform = {
            "TLS_ENABLED": https,
            "TLS_MODE": "self_signed",
            "DOCKER_IN_CONTAINER": True,
            "DOMAIN_PRIMARY": "example.test",
            "domains": {APP: DOMAIN},
            "applications": {APP: {"services": {"sso": {"enabled": True}}}},
        }
        with tempfile.TemporaryDirectory() as workdir:
            playbook = Path(workdir) / "play.yml"
            playbook.write_text(json.dumps([play]), encoding="utf-8")
            extra = Path(workdir) / "extra.json"
            extra.write_text(json.dumps(platform), encoding="utf-8")
            return subprocess.run(
                [
                    "ansible-playbook",
                    "-i",
                    "localhost,",
                    "-c",
                    "local",
                    str(playbook),
                    "-e",
                    f"@{extra}",
                ],
                cwd=PROJECT_ROOT,
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_LOCAL_TEMP": workdir,
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )

    def test_a_platform_without_https_is_refused_by_name(self) -> None:
        done = self.guard(https=False)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("Nod needs HTTPS", done.stdout)
        self.assertIn(f"http://{DOMAIN}", done.stdout)

    def test_a_platform_with_https_passes(self) -> None:
        done = self.guard(https=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
