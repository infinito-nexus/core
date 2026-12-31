# covers: roles/web-app-pihole/tasks/00_core.yml roles/web-app-pihole/tasks/utils/** roles/web-app-pihole/files/shell/start_pod.sh roles/web-app-pihole/meta/volumes.yml roles/web-app-pihole/vars/main.yml plugins/** utils/** roles/web-app-dashboard/tests/integration/python/tasks/**
from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-app-pihole"
HOME = PROJECT_ROOT / "roles" / ROLE
NOBODY_LISTENS = "192.0.2.1"
START = "PIHOLE_POD_START"


def _outcome(task: dict, mode: str, variables: dict, result: str) -> object:
    given = {"applications": {ROLE: {}}, **variables}
    return _play.outcome(ROLE, [task], mode, "pihole", given, result)


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestPodStart(unittest.TestCase):
    def test_the_file_that_the_pod_starts_lies_in_its_mount(self) -> None:
        stage = {"name": ROLE, "tasks_from": "utils/pod_start.yml"}
        with tempfile.TemporaryDirectory() as scratch:
            started = _outcome(
                {"ansible.builtin.include_role": stage},
                KUBERNETES,
                {"PIHOLE_POD_DIR": scratch, START: "/pod/start_pod.sh"},
                START,
            )
            self.assertEqual(
                read_text(str(HOME / "files/shell/start_pod.sh")),
                read_text(str(Path(scratch, Path(str(started)).name))),
            )

    def test_only_a_server_with_its_own_port_is_asked_on_it(self) -> None:
        given = {"DOCKER_REACH_HOST": NOBODY_LISTENS, "TIMEOUT_FACTOR": 0.02}
        [wait] = [
            task
            for task in load_yaml_any(str(HOME / "tasks/00_core.yml"))
            if "wait_for" in task
        ]
        for mode, ended in ((COMPOSE, "Timeout when waiting for"), (KUBERNETES, ROLE)):
            with self.subTest(mode):
                self.assertIn(ended, _outcome(wait, mode, given, "application_id"))


if __name__ == "__main__":
    unittest.main()
