# covers: roles/sys-svc-engine/files/python/infinito_elector/pulse.py
from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
from pathlib import Path

from infinito_elector_src import pulse, roles
from infinito_elector_src.elector import Elector
from infinito_elector_src.roles import run_command


class TestPulse(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.place = Path(folder.name) / "pulse"
        given = mock.patch.dict(os.environ, {pulse.VARIABLE: str(self.place)})
        given.start()
        self.addCleanup(given.stop)
        self.now = time.clock_gettime(time.CLOCK_BOOTTIME)

    def later(self, seconds: float) -> bool:
        """
        Args:
            seconds: how much time has passed.

        Returns:
            Whether the loop counts as one that goes round then.
        """
        with mock.patch.object(
            pulse.time, "clock_gettime", return_value=self.now + seconds
        ):
            return pulse.goes_round()

    def loop(self, *, rounds: int, tick=lambda: None) -> None:
        """
        Args:
            rounds: how often the loop goes round.
            tick: what it does each time.
        """
        elector = Elector(mock.Mock(), mock.Mock(), "m1")
        stop, left = threading.Event(), iter(range(rounds - 1))

        def wait(_seconds: float) -> None:
            if next(left, None) is None:
                stop.set()

        with mock.patch.object(elector, "tick", tick):
            elector.run(stop, wait)

    def test_a_loop_that_stands_still_is_noticed(self) -> None:
        self.loop(rounds=1)
        self.assertTrue(self.later(1))
        self.assertFalse(self.later(pulse.FROZEN_SECONDS + 5))

    def test_a_slow_start_is_no_loop_that_stands_still(self) -> None:
        self.assertTrue(self.later(86_400))
        self.place.write_text("1.0")
        with mock.patch.object(pulse, "container_started", return_value=2.0):
            self.assertTrue(self.later(86_400))

    def test_a_round_of_many_slow_commands_goes_on(self) -> None:
        seen = []

        def ask() -> None:
            for _ in range(3):
                self.place.unlink(missing_ok=True)
                run_command(["true"])
                seen.append(self.place.exists())

        self.loop(rounds=1, tick=ask)
        self.assertEqual([True] * 3, seen)

    def test_an_answer_beside_a_loop_that_hangs_is_no_sign_of_it(self) -> None:
        beside = threading.Thread(target=run_command, args=(["true"],))
        beside.start()
        beside.join()
        self.assertFalse(self.place.exists())

    def test_a_command_without_an_answer_counts_as_going_on(self) -> None:
        with self.assertRaises(roles.RoleError):
            run_command(["false"])
        self.assertTrue(self.place.exists())

    def test_a_loop_that_has_ended_gives_the_engine_its_time(self) -> None:
        self.loop(rounds=2)
        self.assertTrue(self.place.exists())
        pulse.rest()
        self.assertTrue(self.later(86_400))

    def test_a_sign_that_cannot_be_left_ends_no_writer(self) -> None:
        with mock.patch.dict(os.environ, {pulse.VARIABLE: "/proc/none/pulse"}):
            pulse.beat()
            pulse.rest()


if __name__ == "__main__":
    unittest.main()
