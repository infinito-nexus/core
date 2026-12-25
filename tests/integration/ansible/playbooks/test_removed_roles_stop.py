"""A server that still names a removed role is stopped before it is contacted.

The cases run the real ``playbook.yml``, past the deploy command and with
``VALIDATE`` off. The ssh client is a stand-in that records its call and
reports the server as unreachable, so no case changes anything.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml_str

from . import PROJECT_ROOT

MESSAGE = "web-app-minio is no longer part of Infinito.Nexus"
HOST = "server.example"


def _play(
    groups: list[str], applications: dict, *options: str
) -> tuple[int, str, bool]:
    """
    Args:
        groups: the groups the server is in.
        applications: the ``applications`` mapping of its inventory.
        options: further arguments of ``ansible-playbook``.

    Returns:
        ``(exit code, combined output, whether the server was contacted)``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        inventory, ssh, contacted = (
            Path(tmp) / name for name in ("devices.yml", "ssh", "contacted")
        )
        ssh.write_text(f"#!/bin/sh\n: > '{contacted}'\nexit 255\n", encoding="utf-8")
        ssh.chmod(0o700)
        server = {
            "ansible_connection": "ssh",
            "ansible_ssh_executable": str(ssh),
            "applications": applications,
        }
        inventory.write_text(
            dump_yaml_str(
                {
                    "all": {
                        "hosts": {HOST: server},
                        "children": {group: {"hosts": {HOST: {}}} for group in groups},
                    }
                }
            ),
            encoding="utf-8",
        )
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(inventory),
                str(PROJECT_ROOT / "playbook.yml"),
                "-e",
                "VALIDATE=false",
                *options,
            ],
            cwd=str(PROJECT_ROOT),
            env={**os.environ, "ANSIBLE_LOG_PATH": str(Path(tmp) / "play.log")},
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode, result.stdout + result.stderr, contacted.exists()


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestRemovedRoleStopsThePlay(unittest.TestCase):
    def assert_stopped(self, groups: list[str], applications: dict, *options: str):
        code, output, contacted = _play(groups, applications, *options)
        self.assertNotEqual(code, 0, output)
        self.assertIn(MESSAGE, output)
        self.assertFalse(contacted, output)

    def test_the_group_stops_the_play(self):
        self.assert_stopped(["web-app-minio"], {})

    def test_a_bound_application_stops_a_tagged_play(self):
        self.assert_stopped(
            ["web-app-mattermost"],
            {"web-app-mattermost": {"services": {"minio": {"enabled": True}}}},
            "--tags",
            "none-of-the-tags",
        )

    def test_a_server_without_it_is_contacted(self):
        _code, output, contacted = _play(
            ["web-app-mattermost"],
            {"web-app-mattermost": {"services": {"seaweedfs": {"enabled": True}}}},
        )
        self.assertNotIn(MESSAGE, output)
        self.assertTrue(contacted, output)


if __name__ == "__main__":
    unittest.main()
