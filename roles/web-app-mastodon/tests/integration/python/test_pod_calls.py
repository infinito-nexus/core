# covers: roles/web-app-mastodon/** roles/sys-svc-container/files/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._enter import EnterCase
from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-mastodon/files/shell/garbage_collector.sh"
CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"


class TestPodCalls(EnterCase, unittest.TestCase):
    role = "web-app-mastodon"
    pods: ClassVar = {
        "MASTODON_LOCAL_CID": "mastodon",
        "MASTODON_WAIT_LOCAL_CID": "sidekiq",
    }
    facts: ClassVar = {
        "MASTODON_DATABASE_HOST_NODE": "n1",
        "mastodon_design_files": {"results": []},
    }

    elsewhere: ClassVar = {
        "tasks/02_setup.yml": 1,
    }

    def test_every_call_reaches_a_pod_as_its_own_user(self) -> None:
        self.assertEqual(self.entered(), {"mastodon"})

    def test_the_garbage_collector_runs_as_the_user_of_the_pod(self) -> None:
        done, _, entered = self.ask(
            ["bash", str(SCRIPT), "routine"],
            DEPLOYMENT_MODE="kubernetes",
            GARBAGE_COLLECTOR_ADDRESS="web-app-mastodon/mastodon",
            GARBAGE_COLLECTOR_APP_TIMEOUT="30",
            MASTODON_GARBAGE_COLLECTOR_DAYS_ROUTINE="14",
            MASTODON_GARBAGE_COLLECTOR_DAYS_PRESSURE="1",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(entered, ["mastodon"])

    def test_the_garbage_collector_stays_root_where_no_pods_run(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                recorder = self.folder / mode
                recorder.mkdir()
                (recorder / "container").symlink_to(CONTAINER)
                done, _, _ = self.ask(
                    ["bash", str(SCRIPT), "routine"],
                    PATH=f"{recorder}:{self.folder}",
                    DEPLOYMENT_MODE=mode,
                    GARBAGE_COLLECTOR_ADDRESS="mastodon",
                    GARBAGE_COLLECTOR_APP_TIMEOUT="30",
                    MASTODON_GARBAGE_COLLECTOR_DAYS_ROUTINE="14",
                    MASTODON_GARBAGE_COLLECTOR_DAYS_PRESSURE="1",
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(done.stdout.startswith("exec -u root mastodon "))


if __name__ == "__main__":
    unittest.main()
