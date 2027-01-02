from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

AGENT_SCRIPT = b"#!/bin/sh\necho '<<<check_mk>>>'\n"
AGENT_TASKS = PROJECT_ROOT / "roles/svc-net-platform-monitoring/tasks/02_agent.yml"


def fetch_arguments():
    """Returns:
    The arguments of the task that fetches the agent script.
    """
    install = next(task for task in load_yaml_any(str(AGENT_TASKS)) if "block" in task)
    return next(
        task["get_url_retry"] for task in install["block"] if "get_url_retry" in task
    )


class AgentDownloadTests(unittest.TestCase):
    def fetch(self, digest):
        """Args:
        digest: the SHA-256 the platform injects.

        Returns:
            ``(returncode, installed)``: the exit of the real ``get_url``
            module fetching ``AGENT_SCRIPT`` with the checksum the
            install task hands it and whether it reached its
            destination.
        """
        checksum = fetch_arguments().get("checksum", "")
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        rendered = env.from_string(checksum).render(CHECKMK_AGENT_SHA256=digest)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "check_mk_agent.linux")
            source.write_bytes(AGENT_SCRIPT)
            dest = Path(tmp, "check_mk_agent")
            run = subprocess.run(
                [
                    str(Path(sys.executable).parent / "ansible"),
                    "localhost",
                    "-c",
                    "local",
                    "-i",
                    "localhost,",
                    "-m",
                    "ansible.builtin.get_url",
                    "-a",
                    f"url=file://{source} dest={dest} checksum={rendered}",
                ],
                cwd=tmp,
                env={
                    **os.environ,
                    "HOME": tmp,
                    "ANSIBLE_HOME": tmp,
                    "ANSIBLE_LOCAL_TEMP": tmp,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            return run.returncode, dest.exists()

    def test_the_platform_digest_admits_the_agent(self):
        self.assertEqual(
            self.fetch(hashlib.sha256(AGENT_SCRIPT).hexdigest()), (0, True)
        )

    def test_negative_control_a_wrong_digest_is_refused(self):
        code, installed = self.fetch("ab" * 32)
        self.assertNotEqual(code, 0)
        self.assertFalse(installed)


if __name__ == "__main__":
    unittest.main()
