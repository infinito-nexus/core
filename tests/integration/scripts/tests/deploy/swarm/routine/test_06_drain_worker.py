from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

DRAIN = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "06_drain_worker.sh"
)
DOCKER_STUB = Path(__file__).parent / "fixtures" / "drain_docker.sh"
MGR = "lab-mgr"
WRK1 = "lab-wrk-1"
WRK2 = "lab-wrk-2"
IMAGE = "lab-mgr:5000/mirror/n8nio/n8n:3.6.0"
DRAIN_CALL = f"exec {MGR} docker node update --availability drain {WRK1}"


def drain(holders: str, pull: str, load: str) -> tuple[int, list[str]]:
    """
    Args:
        holders: space-separated nodes that already hold the image.
        pull: ``ok`` when ``docker pull`` succeeds on a node, else anything.
        load: ``ok`` when ``docker load`` succeeds on a node, else anything.

    Returns:
        The exit code and the docker calls in order.
    """
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").symlink_to(DOCKER_STUB)
        (bin_dir / "sleep").symlink_to("/bin/true")
        log = Path(tmp) / "calls.log"
        log.touch()
        drill_env = Path(tmp) / "drill.env"
        drill_env.touch()
        env = dict(os.environ)
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
            BASH_ENV="",
            APP_ID="web-app-n8n",
            MGR=MGR,
            WRK1=WRK1,
            WRK2=WRK2,
            SWARM_LAB_MANAGERS=MGR,
            SWARM_LAB_WORKERS=f"{WRK1} {WRK2}",
            INITIAL_NODE=WRK1,
            RESCHED_TIMEOUT="3",
            SWARM_DRILL_ENV=str(drill_env),
            STUB_LOG=str(log),
            STUB_SERVICE="n8n_n8n",
            STUB_IMAGE=IMAGE,
            STUB_HOLDERS=holders,
            STUB_PULL=pull,
            STUB_LOAD=load,
            STUB_TARGET=MGR,
        )
        done = subprocess.run(
            ["bash", str(DRAIN)],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        return done.returncode, calls


def staged_before_drain(calls: list[str], call: str) -> bool:
    return (
        call in calls
        and DRAIN_CALL in calls
        and calls.index(call) < calls.index(DRAIN_CALL)
    )


class TestDrainStagesTheImage(unittest.TestCase):
    def test_every_other_node_pulls_the_image_before_the_drain(self) -> None:
        rc, calls = drain(holders=WRK1, pull="ok", load="ok")
        self.assertEqual(
            [
                rc,
                staged_before_drain(calls, f"exec {MGR} docker pull --quiet {IMAGE}"),
                staged_before_drain(calls, f"exec {WRK2} docker pull --quiet {IMAGE}"),
            ],
            [0, True, True],
        )

    def test_the_drained_node_is_not_staged(self) -> None:
        _, calls = drain(holders=WRK1, pull="ok", load="ok")
        self.assertFalse([c for c in calls if c.startswith(f"exec {WRK1} docker pull")])

    def test_a_node_holding_the_image_pulls_nothing(self) -> None:
        _, calls = drain(holders=f"{WRK1} {MGR}", pull="ok", load="ok")
        self.assertFalse([c for c in calls if c.startswith(f"exec {MGR} docker pull")])

    def test_a_failed_pull_copies_the_image_from_the_drained_node(self) -> None:
        rc, calls = drain(holders=WRK1, pull="down", load="ok")
        self.assertEqual(
            [
                rc,
                staged_before_drain(calls, f"exec {WRK1} docker save {IMAGE}"),
                staged_before_drain(calls, f"exec -i {MGR} docker load"),
                staged_before_drain(calls, f"exec -i {WRK2} docker load"),
            ],
            [0, True, True, True],
        )

    def test_an_image_no_node_can_stage_stops_the_drill_before_the_drain(self) -> None:
        rc, calls = drain(holders=WRK1, pull="down", load="down")
        self.assertEqual([rc != 0, DRAIN_CALL in calls], [True, False])


if __name__ == "__main__":
    unittest.main()
