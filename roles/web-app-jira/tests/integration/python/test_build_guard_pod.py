# covers: roles/web-app-jira/tasks/utils/** roles/web-app-jira/vars/main.yml roles/web-app-jira/meta/services.yml roles/web-app-jira/files/** roles/sys-svc-container/files/** plugins/lookup/container_address.py tests/integration/infrastructure/kubernetes/_tasks.py

from __future__ import annotations

import importlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._tasks import (
    ABSENT,
    PLAYBOOK,
    READY,
    SILENT,
    STARTING,
    Outcome,
    outcome,
)
from utils.modes import KUBERNETES

unit = importlib.import_module(
    "roles.web-app-jira.tests.unit.python.files.test_build_guard"
)

ROLE = "web-app-jira"
RUNNING = "11.3.12"
GUARD = [
    {
        "ansible.builtin.include_role": {
            "name": ROLE,
            "tasks_from": "utils/build_guard.yml",
        }
    }
]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestBuildGuardPod(unittest.TestCase):
    runs: ClassVar[dict[str, Outcome]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            built = Path(scratch) / unit.guard.BUILD_CLASS
            built.parent.mkdir(parents=True)
            built.write_bytes(
                unit.class_file(
                    {
                        unit.guard.BUILD_FIELD: "11030013",
                        unit.guard.VERSION_FIELD: RUNNING,
                    },
                    {},
                )
            )
            cases = {
                "newer": ("11.4.0", READY, scratch),
                "older": ("11.3.9", READY, scratch),
                "starting": ("11.3.9", STARTING, scratch),
                "crashed": ("11.3.9", STARTING, f"{scratch}/absent"),
                "first": ("11.3.9", ABSENT, scratch),
                "silent": ("11.3.9", SILENT, scratch),
            }
            with ThreadPoolExecutor(4) as pool:
                started = {
                    name: pool.submit(
                        outcome,
                        ROLE,
                        "jira",
                        GUARD,
                        KUBERNETES,
                        {"JIRA_INSTALL_DIR": folder, "JIRA_VERSION": version},
                        state=state,
                        runs=True,
                    )
                    for name, (version, state, folder) in cases.items()
                }
                cls.runs = {name: run.result() for name, run in started.items()}

    def test_a_newer_image_may_replace_the_running_one(self) -> None:
        run = self.runs["newer"]
        self.assertEqual(0, run.code, run.log)
        self.assertEqual(1, len(run.calls), run.calls)
        self.assertIn("python3 - --running", run.calls[0])

    def test_an_older_image_stops_the_deploy_and_names_the_running_version(
        self,
    ) -> None:
        for state in ("older", "starting"):
            with self.subTest(state):
                run = self.runs[state]
                self.assertNotEqual(0, run.code, run.log)
                self.assertIn(
                    f"is in use by Jira {RUNNING}, but the pinned image "
                    "atlassian/jira-software:11.3.9 is older",
                    " ".join(run.log.split()),
                )

    def test_a_pod_that_does_not_run_is_named_as_not_compared(self) -> None:
        run = self.runs["crashed"]
        self.assertEqual(0, run.code, run.log)
        self.assertEqual(1, len(run.calls), run.calls)
        self.assertIn("was not compared with 11.3.9", " ".join(run.log.split()))

    def test_a_cluster_that_does_not_answer_stops_the_deploy(self) -> None:
        run = self.runs["silent"]
        self.assertNotEqual(0, run.code, run.log)
        self.assertEqual([], run.calls)

    def test_a_first_deploy_asks_no_pod(self) -> None:
        run = self.runs["first"]
        self.assertEqual(0, run.code, run.log)
        self.assertEqual([], run.calls)


if __name__ == "__main__":
    unittest.main()
