# covers: group_vars/all/18_swarm.yml roles/sys-svc-compose/handlers/kubernetes.yml plugins/lookup/compose_file_args.py
"""A role that builds an image stops before the build when no registry takes it.

The case runs the real handlers up to the build in real Ansible, with a stand-in
for ``compose`` that only writes down its arguments and whether a build record is
switched off.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.docker.paths_utils import get_docker_paths
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

HANDLERS = PROJECT_ROOT / "roles" / "sys-svc-compose" / "handlers" / "kubernetes.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
ROLE = "web-app-navigator"
COMPOSE = Path(__file__).with_name("fixtures") / "build_compose.sh"
PULLED = {"services": {"app": {"image": "app:1"}}}
BUILT = {"services": {"app": {"image": "app:1", "build": {"context": "."}}}}
SHELL = "ansible.builtin.shell"
BUILD_ENVIRONMENT = load_yaml_any(
    str(PROJECT_ROOT / "roles/svc-k3s-member" / ROLE_FILE_META_SERVICES)
)["member"]["build_environment"]


def _tasks() -> list[dict]:
    """
    Returns:
        The handlers from the first one that looks at the role up to the second
        build, as tasks that do not pause between two attempts. The guard of the
        instance directory has a test of its own.
    """
    tasks, builds = [], 0
    for handler in load_yaml_any(str(HANDLERS))[1:]:
        task = {key: item for key, item in handler.items() if key != "listen"}
        tasks.append({**task, "delay": 0} if "delay" in task else task)
        builds += "compose build" in str(handler.get(SHELL))
        if builds == 2:
            return tasks
    raise AssertionError(f"{HANDLERS} no longer builds twice")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestKubernetesBuildNeedsRegistry(unittest.TestCase):
    def _deploy(
        self, model: dict, registry: str, broken: str = ""
    ) -> tuple[int, str, list[str]]:
        """
        Args:
            model: the Compose file of the role.
            registry: the value of ``KUBERNETES_REGISTRY``.
            broken: the arguments ``compose`` fails for.

        Returns:
            The exit code, the output, and a line per build that was started.
        """
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        compose_file = Path(get_docker_paths(ROLE, f"{root}/")["files"]["compose"])
        compose_file.parent.mkdir(parents=True)
        dump_yaml(compose_file, model)
        program = root / "bin" / "compose"
        program.parent.mkdir()
        program.write_text(read_text(str(COMPOSE)))
        program.chmod(0o755)
        play = {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "environment": {
                "COMPOSE_BROKEN": broken,
                "COMPOSE_LOG": str(root / "compose.log"),
                "PATH": f"{program.parent}{os.pathsep}{os.environ['PATH']}",
            },
            "vars": {
                "ansible_python_interpreter": sys.executable,
                "ansible_become": False,
                "application_id": ROLE,
                "DEPLOYMENT_MODE": "kubernetes",
                "DIR_COMPOSITIONS": f"{root}/",
                "KUBERNETES_BUILD_ENVIRONMENT": BUILD_ENVIRONMENT,
                "KUBERNETES_REGISTRY": registry,
                "MASK_CREDENTIALS_IN_LOGS": True,
                "STACK_HOST": "localhost",
            },
            "tasks": _tasks(),
        }
        dump_yaml(root / "play.yml", [play])
        done = subprocess.run(
            [str(PLAYBOOK), "-i", "localhost,", str(root / "play.yml")],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(root / "ansible-home"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        log = root / "compose.log"
        started = read_text(str(log)).splitlines() if log.is_file() else []
        return done.returncode, done.stdout + done.stderr, started

    def test_a_build_without_a_registry_stops_before_it_starts(self) -> None:
        code, output, started = self._deploy(BUILT, "")
        self.assertNotEqual(0, code, output)
        self.assertIn(f"{ROLE} builds its own image, and KUBERNETES_REGIST", output)
        self.assertFalse(started, output)

    def test_every_other_role_goes_on(self) -> None:
        for name, case in {
            "it builds and has a registry": (BUILT, "images.example"),
            "it pulls and has none": (PULLED, ""),
        }.items():
            with self.subTest(name):
                code, output, started = self._deploy(*case)
                self.assertEqual(0, code, output)
                self.assertEqual(["build 1"], started, output)

    def test_no_build_writes_down_when_it_ran(self) -> None:
        code, output, started = self._deploy(BUILT, "images.example", broken="build")
        self.assertEqual(0, code, output)
        self.assertEqual({"build 1", "build --no-cache --pull 1"}, {*started}, output)


if __name__ == "__main__":
    unittest.main()
