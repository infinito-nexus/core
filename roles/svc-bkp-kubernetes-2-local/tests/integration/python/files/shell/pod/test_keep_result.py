# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/keep_result.sh roles/svc-bkp-kubernetes-2-local/files/shell/pod/tell_result.sh utils/kubernetes/backup/programs.py

from __future__ import annotations

import os
import subprocess
import time
import unittest
from pathlib import Path

from utils.kubernetes.backup.programs import KEEP_RESULT, TELL_RESULT, program

from .test_while_awaited import SHELLS, START, PodCase

DAY = 24 * 60 * 60
NAME = "0123456789abcdef"


class TestKeepResult(PodCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.results = self.folder / "results"
        self.results.mkdir()

    def kept(self, shell: str, key: str, text: str, *more: str) -> list[str]:
        """
        Args:
            shell: the shell of the pod.
            key: the name of the result.
            text: the program.
            more: its arguments.
        """
        place = [str(self.results), key]
        return [shell, "-c", program(KEEP_RESULT), shell, *place, text, *more]

    def told(self, shell: str, key: str) -> str:
        done = subprocess.run(
            [shell, "-c", program(TELL_RESULT), shell, str(self.results), key],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        return done.stdout

    def awaited(self, key: str) -> str:
        """
        Args:
            key: the name of a result that comes soon.
        """
        end = time.monotonic() + 20
        while (told := self.told("sh", key)) == "running\n":
            self.assertLess(time.monotonic(), end)
            time.sleep(0.1)
        return told

    def test_the_pod_tells_what_the_program_printed_or_said(self) -> None:
        for shell in SHELLS:
            for number, (text, wanted) in enumerate(
                (
                    ('read -r word; echo "$1 ${word}"', "0\na dump\n"),
                    ("echo printed; echo said >&2", "0\nprinted\n"),
                    ("echo printed; echo said >&2; exit 3", "3\nsaid\n"),
                )
            ):
                with self.subTest(shell=shell, text=text):
                    key = f"{NAME}{shell}{number}"
                    call = self.kept(shell, key, text, "a")
                    done = self.run_in_pod(call, end="itself", fed="dump\n")
                    self.assertEqual("", done["said"])
                    self.assertEqual(wanted, self.told(shell, key))

    def test_the_result_outlives_the_call(self) -> None:
        for shell in SHELLS:
            for end in ("input", "killed"):
                with self.subTest(shell=shell, end=end):
                    key = f"{NAME}{shell}{end}"
                    text = f"{START}; cat >/dev/null; sleep 1; echo complete"
                    self.run_in_pod(self.kept(shell, key, text), end=end)
                    self.assertEqual("0\ncomplete\n", self.awaited(key))

    def test_a_program_without_an_end_is_running_or_lost(self) -> None:
        self.assertEqual("absent\n", self.told("sh", NAME))
        with subprocess.Popen(
            self.kept(
                "bash", NAME, 'echo "$$" >"$1"; exec sleep 50', f"{self.folder}/p"
            ),
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        ) as call:
            try:
                end = time.monotonic() + 20
                while not (self.folder / "p").exists():
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.05)
                self.assertEqual("running\n", self.told("sh", NAME))
            finally:
                os.killpg(call.pid, 9)
        self.assertEqual("lost\n", self.told("sh", NAME))

    def test_a_program_that_lost_the_shell_around_it_is_still_running(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                key, begun = f"{NAME}{shell}", self.folder / f"{shell}-begun"
                with subprocess.Popen(
                    self.kept(shell, key, 'touch "$1"; exec sleep 50', str(begun)),
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                ) as call:
                    try:
                        end = time.monotonic() + 20
                        while not begun.exists():
                            self.assertLess(time.monotonic(), end)
                            time.sleep(0.05)
                        call.kill()
                        call.wait()
                        self.assertEqual("running\n", self.told(shell, key))
                    finally:
                        os.killpg(call.pid, 9)

    def test_a_result_of_the_day_before_goes(self) -> None:
        for name in ("old", "young"):
            self.run_in_pod(self.kept("sh", name, "echo"), end="itself")
        long_ago = time.time() - DAY - 100
        os.utime(self.results / "infinito-result-old", (long_ago, long_ago))
        self.run_in_pod(self.kept("sh", "next", "echo"), end="itself")
        self.assertEqual("absent\n", self.told("sh", "old"))
        self.assertEqual("0\n\n", self.told("sh", "young"))
        self.assertEqual(
            {"infinito-result-young", "infinito-result-next"},
            {path.name for path in Path(self.results).iterdir()},
        )


if __name__ == "__main__":
    unittest.main()
