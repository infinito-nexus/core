# covers: roles/svc-swarm-node/tasks/01_manager.yml
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/svc-swarm-node/tasks/01_manager.yml"
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "manager_container.sh"
WANTED = 15


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTheHeartbeatOfTheSwarm(unittest.TestCase):
    def updates(self, seconds: int) -> list[list[str]]:
        """Args:
            seconds: the heartbeat the swarm has before the deploy.

        Returns:
            Every change of the swarm the tasks of the manager made.
        """
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "heartbeat").write_text(f"{seconds}\n", encoding="utf-8")
            run = play_with_fake_container(
                root,
                FAKE_CONTAINER,
                [{"ansible.builtin.include_tasks": str(TASKS)}],
                {
                    "MASK_CREDENTIALS_IN_LOGS": True,
                    "SWARM_MANAGER_PORT": 2377,
                    "SWARM_NODE_HEARTBEAT_SECONDS": WANTED,
                    "swarm": {"manager": {"advertise_addr": ""}},
                },
                nodes=("manager",),
            )
        self.assertEqual(0, run["rc"], run["output"])
        return [call for call in run["calls"] if call[:2] == ["swarm", "update"]]

    def test_a_swarm_with_another_heartbeat_gets_the_declared_one(self) -> None:
        self.assertEqual(
            [["swarm", "update", "--dispatcher-heartbeat", f"{WANTED}s"]],
            self.updates(5),
        )

    def test_the_next_deploy_leaves_the_swarm_alone(self) -> None:
        self.assertEqual([], self.updates(WANTED))


if __name__ == "__main__":
    unittest.main()
