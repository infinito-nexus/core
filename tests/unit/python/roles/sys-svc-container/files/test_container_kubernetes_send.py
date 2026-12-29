# covers: roles/sys-svc-container/files/python/container_kubernetes.py
from __future__ import annotations

import importlib.util
import signal
import sys
import unittest
from unittest import mock

from . import PROJECT_ROOT

FOLDER = PROJECT_ROOT / "roles/sys-svc-container/files/python"
with mock.patch.object(sys, "path", [str(FOLDER), *sys.path]):
    spec = importlib.util.spec_from_file_location(
        "container_kubernetes", FOLDER / "container_kubernetes.py"
    )
    program = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(program)


class TestSend(unittest.TestCase):
    def ends_at_once(self, calls: list[list[str]]) -> list[bool]:
        """
        Args:
            calls: the command for each pod.

        Returns:
            For each input that starts, whether a SIGTERM ends this program even when
            it arrives while another program takes its place.
        """
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
        seen: list[bool] = []
        with (
            mock.patch.object(
                program,
                "feed",
                lambda _: seen.append(
                    signal.getsignal(signal.SIGTERM) is signal.SIG_DFL
                ),
            ),
            mock.patch.object(program, "become"),
            mock.patch.object(program, "run"),
        ):
            program.send(calls, program.input_of(b"--\n", False, several=False))
        return seen

    def test_a_broken_input_cannot_get_lost_while_kubectl_takes_over(self) -> None:
        self.assertEqual([True], self.ends_at_once([["kubectl"]]))

    def test_the_program_stays_in_charge_between_several_pods(self) -> None:
        self.assertEqual([False, False], self.ends_at_once([["kubectl"], ["kubectl"]]))


if __name__ == "__main__":
    unittest.main()
