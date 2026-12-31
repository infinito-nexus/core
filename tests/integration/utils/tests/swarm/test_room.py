# covers: utils/tests/swarm/room.py roles/sys-svc-compose/files/shell/prune.sh roles/sys-svc-compose/meta/services.yml group_vars/all/00_general.yml
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import read_text
from utils.tests.swarm import room

PROGRAMS = Path(__file__).parent / "fixtures/room"
NODES = {"MGR": "lab-mgr-01", "WRK1": "lab-wrk-01", "WRK2": "lab-wrk-02"}


class TestARoomyNodeKeepsItsImages(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for source in PROGRAMS.glob("*.sh"):
            shutil.copy(source, self.work / source.stem)

    def _commands(self) -> list[list[str]]:
        with (
            unittest.mock.patch.dict(os.environ, NODES),
            unittest.mock.patch.object(room, "_wait_for_late_blocks"),
            unittest.mock.patch.object(room, "run_step", return_value=0) as run,
        ):
            self.assertEqual(room.make_room(), 0)
        return [call.args[0] for call in run.call_args_list]

    def _pruned(self, argv: list[str], *, runner: int, docker: int) -> bool:
        node = next(index for index, arg in enumerate(argv) if arg in NODES.values())
        calls = self.work / f"calls-{argv[node]}-{runner}-{docker}"
        subprocess.run(
            argv[node + 1 :],
            env={
                "PATH": f"{self.work}{os.pathsep}{os.environ['PATH']}",
                "CALLS": str(calls),
                "RUNNER_FREE_MIB": str(runner),
                "DOCKER_FREE_MIB": str(docker),
                **dict(arg.split("=", 1) for arg in argv[:node] if "=" in arg),
            },
            check=True,
            capture_output=True,
        )
        return "image prune" in read_text(str(calls))

    def test_every_node_is_pruned_when_the_runner_runs_short(self) -> None:
        commands = self._commands()
        self.assertEqual(len(commands), len(NODES))
        for argv, node in zip(commands, NODES.values(), strict=True):
            with self.subTest(node=node):
                self.assertIn(node, argv)
                self.assertTrue(self._pruned(argv, runner=13785, docker=24000))

    def test_only_a_node_short_of_room_loses_its_images(self) -> None:
        argv = self._commands()[0]
        for runner, docker, pruned in (
            (90000, 24000, False),
            (90000, 40000, False),
            (90000, 9000, True),
            (16000, 24000, False),
        ):
            with self.subTest(runner=runner, docker=docker):
                self.assertEqual(
                    self._pruned(argv, runner=runner, docker=docker), pruned
                )


if __name__ == "__main__":
    unittest.main()
