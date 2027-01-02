from __future__ import annotations

import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.plugins.filter.core import FilterModule as AnsibleFilters
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "roles.web-app-checkmk.tests.unit.python.files.provision.test_monitoring_identity"
)
ROLE = _unit.ROLE


class TestTheAgentInstaller(unittest.TestCase):
    def test_a_lost_public_half_is_made_again_from_the_private_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp, "agent")
            script = ROLE / "files" / "shell" / "monitoring_agent.sh"
            argv = ["sh", str(script), str(key), str(Path(tmp, "bin", "program"))]
            printed = []
            for _ in range(2):
                run = subprocess.run(
                    argv, input="", capture_output=True, text=True, check=False
                )
                printed.append((run.returncode, run.stdout.splitlines()[:1]))
                key.with_name("agent.pub").unlink(missing_ok=True)
        self.assertEqual(printed[0][0], 0)
        self.assertEqual(printed[1], printed[0])

    def test_the_private_key_never_leaves_the_site(self) -> None:
        public = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleMonitoringKey0123456789"
        private = "-----BEGIN OPENSSH PRIVATE KEY-----\nprivate-key-body\n"
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp, "keys", "agent")
            key.parent.mkdir()
            key.write_text(private, encoding="utf-8")
            key.with_name("agent.pub").write_text(
                f"{public} infinito-monitoring\n", encoding="utf-8"
            )
            run = subprocess.run(
                [
                    "sh",
                    "-c",
                    read_text(str(ROLE / "files" / "shell" / "monitoring_agent.sh")),
                    "monitoring_agent",
                    str(key),
                    str(Path(tmp, "bin", "infinito_agent_ssh")),
                ],
                input="#!/bin/sh\n",
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(
            (run.returncode, run.stdout.splitlines()), (0, [public, "CHANGED"])
        )
        self.assertNotIn("private-key-body", run.stdout + run.stderr)
        tasks = load_yaml_any(str(ROLE / "tasks" / "utils" / "monitoring.yml"))
        handoff = next(
            task
            for task in tasks
            if task.get("ansible.builtin.include_role", {}).get("name")
            == "web-app-openbao"
        )
        environment = NativeEnvironment(undefined=StrictUndefined)
        environment.filters.update(AnsibleFilters().filters())
        record = environment.from_string(handoff["loop"][1]).render(
            CHECKMK_AGENT_KEY_RECORD=load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
                "CHECKMK_AGENT_KEY_RECORD"
            ],
            checkmk_monitoring_agent={"stdout_lines": run.stdout.splitlines()},
        )
        self.assertEqual(
            record,
            {
                "mount": "platform",
                "path": "monitoring/agent-key",
                "data": {"public_key": public},
            },
        )


if __name__ == "__main__":
    unittest.main()
