from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

COMMIT = (
    PROJECT_ROOT
    / "roles"
    / "web-app-semaphore"
    / "tasks"
    / "utils"
    / "project"
    / "fixture"
    / "commit.yml"
)
PROVISION_TASK = "🗂️ Provision an inventory that deploys to the shared target"
HOST = "target"
APPLICATION = "web-svc-html"


def provisioned_host_vars(axes: dict[str, str]) -> dict:
    """Provision the target inventory the way the fixture task does under CI axes.

    Args:
        axes: the axis variables the CI row exports, e.g. ``{"network": "multi"}``.

    Returns:
        The target's host_vars.
    """
    task = next(
        task for task in load_yaml_any(str(COMMIT)) if task["name"] == PROVISION_TASK
    )
    with tempfile.TemporaryDirectory() as scratch:
        inventory = Path(scratch) / "inventory"
        password = Path(scratch) / "vault-password"
        password.write_text("fixture-network-axis", encoding="utf-8")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "cli.administration.inventory.provision",
                str(inventory),
                "--host",
                HOST,
                "--include",
                APPLICATION,
                "--vault-password-file",
                str(password),
                "--vars",
                '{"DOMAIN_PRIMARY": "main.example.test"}',
            ],
            cwd=PROJECT_ROOT,
            env={**os.environ, **axes, **task.get("environment", {})},
            check=True,
            capture_output=True,
        )
        return load_yaml_any(str(inventory / "host_vars" / f"{HOST}.yml")) or {}


class TestTargetIgnoresThePlatformAxes(unittest.TestCase):
    def test_a_multi_network_axis_does_not_reach_the_target(self) -> None:
        self.assertNotEqual(
            provisioned_host_vars({"network": "multi"}).get("NETWORK_MODE"), "multi"
        )

    def test_a_disable_axis_does_not_switch_off_the_targets_services(self) -> None:
        services = (
            provisioned_host_vars({"disable": "tor"})
            .get("applications", {})
            .get(APPLICATION, {})
            .get("services", {})
        )
        self.assertNotEqual(services.get("tor", {}).get("enabled"), False)


if __name__ == "__main__":
    unittest.main()
