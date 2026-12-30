# covers: utils/tests/swarm/room.py utils/tests/swarm/matrix.py
from __future__ import annotations

import os
import unittest
import unittest.mock

from utils.tests.swarm import matrix, room

NODES = {"MGR": "lab-mgr-01", "WRK1": "lab-wrk-01", "WRK2": "lab-wrk-02"}


class TestMakeRoom(unittest.TestCase):
    @unittest.mock.patch.dict(os.environ, NODES)
    @unittest.mock.patch.object(room, "_wait_for_late_blocks")
    @unittest.mock.patch.object(room, "run_step", side_effect=(0, 7))
    def test_a_node_that_cannot_be_pruned_ends_the_step(self, run, wait) -> None:
        self.assertEqual(room.make_room(), 7)
        self.assertEqual(run.call_count, 2)
        wait.assert_not_called()

    def test_the_wait_lasts_until_the_runner_has_the_room(self) -> None:
        for free, sleeps in (
            ((15360,), 0),
            ((14000,) * 8 + (15400,), 8),
            ((14000,) * room._SETTLE_ROUNDS, room._SETTLE_ROUNDS),
        ):
            with (
                self.subTest(sleeps=sleeps),
                unittest.mock.patch.object(
                    room, "_free_mib", side_effect=(*free, free[-1])
                ),
                unittest.mock.patch.object(room.time, "sleep") as sleep,
            ):
                room._wait_for_late_blocks(15360)
                self.assertEqual(sleep.call_count, sleeps)


class TestTheBackupPhase(unittest.TestCase):
    def _steps(self, room_rc: int) -> tuple[int, list[str]]:
        steps = unittest.mock.Mock()
        steps.make_room.return_value = room_rc
        steps.deploy_backup_host.return_value = 0
        steps.run_step.return_value = 0
        names = ("make_room", "deploy_backup_host", "run_step")
        with unittest.mock.patch.multiple(
            matrix, **{name: getattr(steps, name) for name in names}
        ):
            rc = matrix._backup_phase(
                app_id="web-app-n8n",
                inv_dir="/inv",
                deploy_extras="/inv/deploy.yml",
                drill_extras="/inv/drill.yml",
            )
        return rc, [call[0] for call in steps.mock_calls]

    def test_room_is_made_before_the_backup_host_deploys(self) -> None:
        self.assertEqual(
            self._steps(0), (0, ["make_room", "deploy_backup_host", "run_step"])
        )

    def test_nothing_deploys_when_no_room_could_be_made(self) -> None:
        self.assertEqual(self._steps(3), (3, ["make_room"]))


if __name__ == "__main__":
    unittest.main()
