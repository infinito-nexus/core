# covers: roles/web-svc-seaweedfs/tasks/utils/s3_config/reload.yml roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml plugins/lookup/path_absolute.py roles/web-svc-seaweedfs/tests/integration/python/**

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ClassVar

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.modes import COMPOSE, KUBERNETES, SWARM

RELOAD = PROJECT_ROOT / "roles/web-svc-seaweedfs/tasks/utils/s3_config/reload.yml"
APPLY = Path("roles/sys-svc-compose/tasks/utils/kubernetes/apply.yml")
FIXTURES = Path(__file__).parent / "fixtures"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
SIGNAL = ["container kill --signal HUP the-gateway"]
RUNS = tuple(
    (mode, changed)
    for mode in (COMPOSE, SWARM, KUBERNETES)
    for changed in (True, False)
)


def _play(root: Path, variables: dict[str, object]) -> None:
    """
    Args:
        root: the folder of this run; the calls land in its file ``calls``.
        variables: what the play knows about the deployment.
    """
    play, tools = root / "play.yml", root / "bin"
    tasks = [{"ansible.builtin.include_tasks": str(RELOAD)}]
    dump_yaml(play, [{"hosts": "localhost", "gather_facts": False, "tasks": tasks}])
    given = ["-i", "localhost,", str(play), "-e", json.dumps(variables)]
    done = subprocess.run(
        [str(PLAYBOOK), *given],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(root / "calls"),
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(root / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise AssertionError(done.stdout + done.stderr)


def _run(root: Path, mode: str, changed: bool) -> list[str]:
    """
    Args:
        root: an empty folder for this run.
        mode: the deployment mode of the play.
        changed: whether the play wrote a new s3.json before.

    Returns:
        What the task called, one line per call.
    """
    calls, tools, apply = root / "calls", root / "bin", root / APPLY
    tools.mkdir(parents=True)
    apply.parent.mkdir(parents=True)
    apply.symlink_to(FIXTURES / "apply.yml")
    (tools / "container").symlink_to(FIXTURES / "container.sh")
    _play(
        root,
        {
            "calls": str(calls),
            "application_id": "web-svc-seaweedfs",
            "seaweedfs_s3_config": {"changed": changed},
            "SEAWEEDFS_CONTAINER_ADDRESS": "the-gateway",
            "IS_STACK_HOST": True,
            "DEPLOYMENT_MODE": mode,
            "IS_COMPOSE_MODE": mode == COMPOSE,
            "IS_SWARM_MODE": mode == SWARM,
            "IS_KUBERNETES_MODE": mode == KUBERNETES,
            "IS_CLUSTER_MODE": mode != COMPOSE,
            "ansible_become": False,
            "ansible_connection": "local",
            "ansible_python_interpreter": sys.executable,
        },
    )
    return read_text(str(calls)).splitlines() if calls.is_file() else []


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestReloadModes(unittest.TestCase):
    called: ClassVar[dict[tuple[str, bool], list[str]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as scratch, ThreadPoolExecutor() as pool:
            started = {
                run: pool.submit(_run, Path(scratch) / f"{run[0]}-{run[1]}", *run)
                for run in RUNS
            }
            cls.called = {run: done.result() for run, done in started.items()}

    def test_a_running_container_reads_the_new_file_on_a_signal(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode):
                self.assertEqual(SIGNAL, self.called[mode, True])

    def test_a_pod_gets_the_new_file_from_an_apply_and_no_signal(self) -> None:
        self.assertEqual(
            ["apply web-svc-seaweedfs recreate=False"], self.called[KUBERNETES, True]
        )

    def test_an_unchanged_file_starts_nothing(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                self.assertEqual([], self.called[mode, False])


if __name__ == "__main__":
    unittest.main()
