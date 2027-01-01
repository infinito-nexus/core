# covers: roles/web-app-keycloak/files/python/pod_rest.py roles/web-app-keycloak/files/python/keycloak_admin.py roles/web-app-keycloak/tests/integration/python/fixtures/pod_container.sh roles/web-app-keycloak/tests/integration/python/files/fixtures/_show_admin.py
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

PROGRAMS = PROJECT_ROOT / "roles/web-app-keycloak/files/python"
FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER = (
    PROJECT_ROOT
    / "roles/web-app-keycloak/tests/integration/python/fixtures/pod_container.sh"
)
ADMIN = ("administrator", "pass word=1&2")


class TestPodRest(unittest.TestCase):
    def _run(self, pods: str) -> subprocess.CompletedProcess[str]:
        """
        Args:
            pods: the pods that hold Keycloak.

        Returns:
            One run of a script that prints the admin it found and its stdin.
        """
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name)
        (folder / "container").symlink_to(CONTAINER)
        given = {
            "KC_PODS": pods,
            "KC_PID": "self",
            "PYTHONPATH": str(PROGRAMS),
            "STUB_STATE": str(folder),
            "STUB_ADMIN": ADMIN[0],
            "STUB_PASSWORD": ADMIN[1],
            "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
        }
        return subprocess.run(
            [
                sys.executable,
                str(PROGRAMS / "pod_rest.py"),
                str(FIXTURES / "_show_admin.py"),
            ],
            input="what the task sends",
            env={**os.environ, **given},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_script_finds_the_admin_of_the_pod_and_its_input(self) -> None:
        done = self._run("web-app-keycloak/keycloak")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [*ADMIN, "what the task sends"])

    def test_no_script_runs_without_an_answer_of_the_pod(self) -> None:
        done = self._run("web-app-keycloak/missing")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")
        self.assertIn("web-app-keycloak/missing", done.stderr)


if __name__ == "__main__":
    unittest.main()
