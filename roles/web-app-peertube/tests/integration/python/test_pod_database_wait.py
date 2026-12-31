# covers: roles/web-app-peertube/tasks/upgrade/detect.yml roles/web-app-peertube/vars/main.yml roles/web-app-peertube/meta/services.yml roles/sys-svc-container/files/** plugins/lookup/database.py tests/integration/infrastructure/kubernetes/_tasks.py

from __future__ import annotations

import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from itertools import takewhile
from pathlib import Path
from typing import Any, ClassVar

from tests.integration.infrastructure.kubernetes._tasks import (
    ABSENT,
    PLAYBOOK,
    SILENT,
    STARTING,
    Outcome,
    outcome,
)
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import KUBERNETES

ROLE = "web-app-peertube"
DETECT = PROJECT_ROOT / "roles" / ROLE / "tasks/upgrade/detect.yml"
REPAIR = "Repair the pod and deploy again."


def _steps() -> list[dict[str, Any]]:
    """
    Returns:
        The tasks that look at the existing data, without the plan that needs the
        filters of the role. The wait for the database gives up after two tries.
    """
    tasks = copy.deepcopy(load_yaml_any(str(DETECT)))
    steps = list(takewhile(lambda task: "ansible.builtin.set_fact" not in task, tasks))
    (wait,) = [
        task for step in steps for task in step.get("block", ()) if "until" in task
    ]
    wait.update(retries=2, delay=0)
    return steps


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheWaitForTheDatabasePod(unittest.TestCase):
    runs: ClassVar[dict[str, Outcome]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        with tempfile.TemporaryDirectory() as scratch:
            recorded = Path(scratch, "recorded")
            recorded.write_text("8.3.1\n")
            missing = Path(scratch, "missing")
            cases = {
                "unready": (STARTING, missing),
                "unready but recorded": (STARTING, recorded),
                "first deploy": (ABSENT, missing),
                "silent": (SILENT, missing),
                "silent but recorded": (SILENT, recorded),
            }
            with ThreadPoolExecutor(4) as pool:
                started = {
                    name: pool.submit(
                        outcome,
                        ROLE,
                        "database",
                        _steps(),
                        KUBERNETES,
                        {"PEERTUBE_RELEASE_MARKER": str(marker)},
                        state=state,
                    )
                    for name, (state, marker) in cases.items()
                }
                cls.runs = {name: run.result() for name, run in started.items()}

    def test_a_pod_that_never_gets_ready_stops_the_deploy_with_the_repair(
        self,
    ) -> None:
        run = self.runs["unready"]
        self.assertNotEqual(0, run.code, run.log)
        self.assertIn(REPAIR, " ".join(run.log.split()))

    def test_a_deploy_goes_on_without_a_look_at_the_data(self) -> None:
        for name in ("unready but recorded", "first deploy"):
            with self.subTest(name):
                run = self.runs[name]
                self.assertEqual(0, run.code, run.log)
                self.assertEqual([], run.calls)

    def test_a_cluster_that_does_not_answer_stops_the_deploy_with_its_error(
        self,
    ) -> None:
        for name in ("silent", "silent but recorded"):
            with self.subTest(name):
                run = self.runs[name]
                self.assertNotEqual(0, run.code, run.log)
                self.assertNotIn(REPAIR, " ".join(run.log.split()))
                self.assertIn("cat: ", run.log.rpartition("TASK [")[2])


if __name__ == "__main__":
    unittest.main()
