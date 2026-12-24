# covers: ansible.cfg meta/distros.yml group_vars/all/01_modes.yml roles/web-app-mattermost/meta/services.yml
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.deploy.dedicated import command

DEVICES = """all:
  hosts:
    host.example: {}
  children:
    web-app-mattermost:
      hosts:
        host.example: {}
"""
MINIO_GROUP = """    web-app-minio:
      hosts:
        host.example: {}
"""
HOST_VARS = """applications:
  web-app-mattermost:
    services:
      %s:
        enabled: true
"""


class TestADeployStopsOnARemovedRole(unittest.TestCase):
    def deploy(
        self, name: str, devices: str, host_vars: str, *options: str
    ) -> tuple[mock.MagicMock, str, int]:
        """
        Args:
            name: the name of the inventory file; without a suffix it is INI.
            devices: the inventory file.
            host_vars: the variables of its host.
            options: further arguments of the deploy command.

        Returns:
            The playbook runner stand-in, stderr and the exit status.
        """
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            inventory = Path(tmp) / name
            inventory.write_text(devices, encoding="utf-8")
            (Path(tmp) / "host_vars").mkdir()
            (Path(tmp) / "host_vars" / "host.example.yml").write_text(
                host_vars, encoding="utf-8"
            )
            with (
                mock.patch.object(command, "pull_or_exit"),
                mock.patch.object(command, "run_ansible_playbook") as runner,
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(stderr),
            ):
                try:
                    status = command.main([str(inventory), *options])
                except SystemExit as exc:
                    status = exc.code
        return runner, stderr.getvalue(), status

    def assert_stopped(
        self, name: str, devices: str, host_vars: str, *options: str
    ) -> None:
        runner, stderr, status = self.deploy(name, devices, host_vars, *options)
        self.assertEqual(status, 1)
        runner.assert_not_called()
        self.assertEqual(
            stderr.count("web-app-minio is no longer part of Infinito.Nexus"), 1
        )

    def test_the_group_stops_the_deploy(self) -> None:
        for name, devices in (
            ("devices.yml", DEVICES + MINIO_GROUP),
            ("devices", "[web-app-minio]\nhost.example\n"),
        ):
            with self.subTest(name=name):
                self.assert_stopped(name, devices, HOST_VARS % "seaweedfs")

    def test_a_deploy_of_the_role_itself_gets_the_same_message(self) -> None:
        self.assert_stopped(
            "devices.yml",
            DEVICES + MINIO_GROUP,
            HOST_VARS % "seaweedfs",
            "--id",
            "web-app-minio",
        )

    def test_an_application_bound_to_it_stops_the_deploy(self) -> None:
        self.assert_stopped("devices.yml", DEVICES, HOST_VARS % "minio")

    def test_a_limited_deploy_leaves_the_judgement_to_the_play(self) -> None:
        self.assert_deployed(DEVICES + MINIO_GROUP, "--limit", "other.example")

    def test_an_inventory_without_it_deploys(self) -> None:
        self.assert_deployed(DEVICES)

    def assert_deployed(self, devices: str, *options: str) -> None:
        runner, stderr, status = self.deploy(
            "devices.yml", devices, HOST_VARS % "seaweedfs", *options
        )
        self.assertEqual((status, stderr), (0, ""))
        runner.assert_called_once()


if __name__ == "__main__":
    unittest.main()
