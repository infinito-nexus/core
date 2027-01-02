from __future__ import annotations

import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-openbao.tests.unit.python.test_audit_device"
)
ROLE_DIR = _unit.ROLE_DIR
jinja_env = _unit.jinja_env
role_vars = _unit.role_vars
FIXTURES = ROLE_DIR / "tests/integration/python/fixtures"
TEMPLATE = '{"token_policies": ["monitoring"]}'
OTHER = '{"token_policies": ["monitoring", "tenant"]}'


class TestTheRoleOfTheMonitoringTemplate(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        (self.scratch / "container").symlink_to(FIXTURES / "container_exec.sh")
        (self.scratch / "bao").symlink_to(FIXTURES / "bao" / "role.sh")
        self.held = self.scratch / "role.json"

    def bind(self, refuses: str = "") -> subprocess.CompletedProcess[str]:
        """
        Args:
            refuses: the verb OpenBao refuses, none when empty.

        Returns:
            The command of the deploy task that binds the role, run against a
            container whose OpenBao is the fixture.
        """
        values = role_vars()
        task = next(
            inner
            for outer in load_yaml_any(str(ROLE_DIR / "tasks/07_workspaces.yml"))
            for inner in outer.get("block", [])
            if inner.get("register") == "openbao_monitoring_role"
        )
        environment = jinja_env()
        environment.globals["lookup"] = lambda _kind, name: read_text(
            str(ROLE_DIR / "files" / name)
        )
        command = environment.from_string(task["ansible.builtin.shell"]).render(
            OPENBAO_LOCAL_CID="openbao-cid",
            OPENBAO_JWT_MOUNT=values["OPENBAO_JWT_MOUNT"],
            OPENBAO_MONITORING_ROLE=values["OPENBAO_MONITORING_ROLE"],
        )
        return subprocess.run(
            ["sh", "-c", command],
            input=TEMPLATE,
            capture_output=True,
            check=False,
            env={
                **os.environ,
                "PATH": f"{self.scratch}{os.pathsep}{os.environ['PATH']}",
                "BAO_ROLE_PATH": f"auth/{values['OPENBAO_JWT_MOUNT']}/role/{values['OPENBAO_MONITORING_ROLE']}",
                "BAO_ROLE_FILE": str(self.held),
                "BAO_REFUSES": refuses,
            },
            text=True,
            timeout=30,
        )

    def test_a_first_deploy_writes_the_role_and_a_second_one_changes_nothing(
        self,
    ) -> None:
        first, second = self.bind(), self.bind()
        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr)
        self.assertEqual(
            (first.stdout.strip(), second.stdout.strip()), ("OPENBAO_CHANGED", "")
        )
        self.assertEqual(
            self.held.read_text(encoding="utf-8"),  # nocheck: cache-read
            TEMPLATE,
        )

    def test_a_role_somebody_widened_is_taken_back_and_reported(self) -> None:
        self.held.write_text(OTHER, encoding="utf-8")
        again = self.bind()
        self.assertEqual(
            (again.returncode, again.stdout.strip()), (0, "OPENBAO_CHANGED")
        )
        self.assertEqual(
            self.held.read_text(encoding="utf-8"),  # nocheck: cache-read
            TEMPLATE,
        )

    def test_a_refused_write_or_read_fails_the_deploy(self) -> None:
        for verb in ("write", "read"):
            with self.subTest(refused=verb):
                result = self.bind(refuses=verb)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("OPENBAO_CHANGED", result.stdout)
                self.assertIn("permission denied", result.stderr)


if __name__ == "__main__":
    unittest.main()
