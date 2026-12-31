# covers: roles/web-app-confluence/tasks/utils/** roles/web-app-confluence/vars/main.yml roles/web-app-confluence/meta/services.yml roles/web-app-confluence/files/python/build_guard.py roles/sys-svc-container/files/** plugins/lookup/container_address.py tests/integration/infrastructure/kubernetes/_tasks.py

from __future__ import annotations

import tempfile
import unittest
import zipfile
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
from utils.modes import COMPOSE, KUBERNETES

ROLE = "web-app-confluence"
RUNNING = "10.2.18"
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
            root = Path(scratch)
            library = root / "install" / "confluence" / "WEB-INF" / "lib"
            library.mkdir(parents=True)
            jar = library / f"com.atlassian.confluence.confluence-{RUNNING}.jar"
            with zipfile.ZipFile(jar, "w") as archive:
                archive.writestr(
                    "com/atlassian/confluence/default.properties",
                    f"version.number={RUNNING}\nbuild.number=10218\n",
                )
            (root / "home").mkdir()
            (root / "home" / "confluence.cfg.xml").write_text(
                "<buildNumber>10218</buildNumber>"
            )
            cases = {
                "newer": (KUBERNETES, "10.3.0", READY, "install"),
                "older": (KUBERNETES, "10.2.9", READY, "install"),
                "starting": (KUBERNETES, "10.2.9", STARTING, "install"),
                "crashed": (KUBERNETES, "10.2.9", STARTING, "absent"),
                "first": (KUBERNETES, "10.2.9", ABSENT, "install"),
                "silent": (KUBERNETES, "10.2.9", SILENT, "install"),
                "compose": (COMPOSE, "10.2.9", READY, "install"),
            }
            with ThreadPoolExecutor(4) as pool:
                started = {
                    name: pool.submit(
                        outcome,
                        ROLE,
                        "confluence",
                        GUARD,
                        mode,
                        {
                            "CONFLUENCE_HOME": str(root / "home"),
                            "CONFLUENCE_INSTALL_DIR": str(root / folder),
                            "CONFLUENCE_VERSION": version,
                        },
                        state=state,
                        runs=True,
                    )
                    for name, (mode, version, state, folder) in cases.items()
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
                    "the home in volume confluence_data is in use by Confluence "
                    f"{RUNNING}, but the pinned image atlassian/confluence:10.2.9 "
                    "is older",
                    " ".join(run.log.split()),
                )

    def test_a_pod_that_does_not_run_is_named_as_not_compared(self) -> None:
        run = self.runs["crashed"]
        self.assertEqual(0, run.code, run.log)
        self.assertEqual(1, len(run.calls), run.calls)
        self.assertIn("was not compared with 10.2.9", " ".join(run.log.split()))

    def test_a_cluster_that_does_not_answer_stops_the_deploy(self) -> None:
        run = self.runs["silent"]
        self.assertNotEqual(0, run.code, run.log)
        self.assertEqual([], run.calls)

    def test_a_first_deploy_asks_no_pod(self) -> None:
        run = self.runs["first"]
        self.assertEqual(0, run.code, run.log)
        self.assertEqual([], run.calls)

    def test_compose_still_looks_for_the_volume(self) -> None:
        run = self.runs["compose"]
        self.assertEqual(0, run.code, run.log)
        self.assertEqual(
            ["container volume ls --quiet --filter name=^confluence_data$"], run.calls
        )


if __name__ == "__main__":
    unittest.main()
