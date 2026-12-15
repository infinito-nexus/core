from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

READ = (
    PROJECT_ROOT
    / "roles"
    / "svc-swarm-node"
    / "tasks"
    / "utils"
    / "ingress_guard"
    / "read.yml"
)
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "ingress_guard_read_container.sh"


def read_script() -> str:
    """
    Returns:
        The read task's script, rendered as Ansible renders it.
    """
    (task,) = load_yaml_any(str(READ))
    return (
        jinja2.Environment(
            autoescape=jinja2.select_autoescape(default_for_string=False)
        )
        .from_string(task["ansible.builtin.shell"])
        .render()
    )


def run_read(state: str, control: str) -> subprocess.CompletedProcess[str]:
    """
    Args:
        state: the ``Swarm.LocalNodeState`` the stack host reports.
        control: the ``Swarm.ControlAvailable`` it reports.

    Returns:
        The read task's script run against a ``container`` CLI that reports
        *state* and *control*.
    """
    script = read_script()
    with tempfile.TemporaryDirectory() as bin_dir:
        (Path(bin_dir) / "container").symlink_to(FAKE_CONTAINER)
        return subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": bin_dir + os.pathsep + os.environ["PATH"],
                "SWARM_STATE": state,
                "SWARM_CONTROL": control,
            },
        )


class TestIngressGuardRead(unittest.TestCase):
    def test_an_active_member_without_control_fails_the_read(self) -> None:
        result = run_read("active", "false")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_a_manager_prints_every_service_and_node(self) -> None:
        result = run_read("active", "true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["port null", "node 10.0.0.2"])

    def test_a_host_outside_any_swarm_prints_nothing(self) -> None:
        result = run_read("inactive", "false")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_a_host_without_the_container_cli_fails_the_read(self) -> None:
        with tempfile.TemporaryDirectory() as empty_bin:
            result = subprocess.run(
                [shutil.which("bash"), "-c", read_script()],
                capture_output=True,
                text=True,
                check=False,
                env={"PATH": empty_bin},
            )
        self.assertEqual(result.returncode, 127, result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
