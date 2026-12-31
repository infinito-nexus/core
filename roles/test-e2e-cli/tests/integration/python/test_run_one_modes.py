# covers: ansible.cfg group_vars/all/18_swarm.yml roles/test-e2e-cli/** roles/sys-svc-compose/defaults/main.yml roles/sys-svc-compose/tasks/utils/swarm/resolve/host_cid.yml roles/sys-svc-compose/tasks/utils/swarm/wait_converged.yml roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/lookup/** tests/integration/ansible/playbooks/_lab.py roles/sys-svc-container/tests/integration/python/files/** roles/test-e2e-cli/tests/integration/python/fixtures/**
from __future__ import annotations

import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from tests.integration.ansible.playbooks._lab import PLAYBOOK, run
from utils.cache.files import read_text

from . import PROJECT_ROOT

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

FIXTURES = Path(__file__).with_name("fixtures")
ROLE = "web-app-x"
HOSTS = ("one", "two")


class Outcome(NamedTuple):
    code: int
    said: str
    pods: list[str]
    containers: list[str]


def program(target: Path, source: Path) -> None:
    """
    Args:
        target: the program to put in place.
        source: the file to take it from.
    """
    shutil.copy(source, target)
    target.chmod(0o755)


def deploy(groups: dict[str, list[str]], *, running: bool) -> Outcome:
    """
    Args:
        groups: the groups beside the one of the role, which decide the mode.
        running: whether the pod of the role runs.

    Returns:
        How the command tests of two hosts ended, and what they ran where.
    """
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        tools, roles = folder / "tools", folder / "roles"
        tools.mkdir()
        roles.mkdir()
        shutil.copytree(FIXTURES / ROLE, roles / ROLE)
        for name in ("test-e2e-cli", "sys-svc-compose"):
            (roles / name).symlink_to(PROJECT_ROOT / "roles" / name)
        _installed.install(tools)
        program(tools / "docker", FIXTURES / "docker.sh")
        program(tools / "python3", FIXTURES / "python3.sh")
        program(
            tools / "kubectl", Path(_pods.__file__).parent / "fixtures" / "kubectl.sh"
        )
        answer, pods = folder / "answer.json", folder / "pods.json"
        answer.write_text(json.dumps(_pods.deployment()))
        pods.write_text(json.dumps({"items": [_pods.pod("app-a")] if running else []}))
        logs = [folder / "kubectl.log", folder / "docker.log"]
        for log in logs:
            log.touch()
        play = {
            "hosts": ROLE,
            "gather_facts": False,
            "vars_files": [str(PROJECT_ROOT / "group_vars/all/18_swarm.yml")],
            "vars": {
                "applications": {ROLE: {"services": {"app": {"name": "x-container"}}}},
                "allowed_applications": [ROLE],
                "DEPLOY_IS_UPDATE": False,
                "TIMEOUT_FACTOR": 1,
                "TEST_E2E_CLI_STAGE_BASE_DIR": f"{folder}/{{{{ inventory_hostname }}}}",
            },
            "tasks": [{"ansible.builtin.include_role": {"name": "test-e2e-cli"}}],
        }
        environment = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "REAL_PYTHON": sys.executable,
            "DOCKER_LOG": str(logs[1]),
            "KUBECTL_LOG": str(logs[0]),
            "KUBECTL_ANSWER": str(answer),
            "KUBECTL_PODS": str(pods),
        }
        code, said = run(folder, [play], {ROLE: list(HOSTS), **groups}, environment)
        calls = [
            [
                line
                for line in read_text(str(log)).splitlines()
                if line.startswith("exec ")
            ]
            for log in logs
        ]
    return Outcome(code, said, *calls)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRunOneModes(unittest.TestCase):
    def test_the_stack_host_of_a_cluster_asks_the_pod_once(self) -> None:
        outcome = deploy({"svc-k8s-api": ["two"]}, running=True)
        self.assertEqual(0, outcome.code, outcome.said)
        self.assertEqual(
            [f"exec --namespace {ROLE} deployment/app -- true"], outcome.pods
        )
        self.assertEqual([], outcome.containers)

    def test_a_pod_that_does_not_run_fails_the_deploy(self) -> None:
        outcome = deploy({"svc-k8s-api": ["two"]}, running=False)
        self.assertNotEqual(0, outcome.code)
        self.assertIn(f"{ROLE}/app is not running", outcome.said)
        self.assertEqual([], outcome.pods)

    def test_each_host_outside_a_cluster_asks_its_own_container(self) -> None:
        outcome = deploy({}, running=True)
        self.assertEqual(0, outcome.code, outcome.said)
        self.assertEqual(["exec x-container true"] * len(HOSTS), outcome.containers)
        self.assertEqual([], outcome.pods)


if __name__ == "__main__":
    unittest.main()
