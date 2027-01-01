# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/** utils/kubernetes/backup/programs.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/given_up/**

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.kubernetes.backup.programs import WHILE_AWAITED, program

SHELLS = ("bash", "sh")
SUBREAPER = 36
HARMLESS = {0, 1}
START = ': >"${STARTED}"'
GIVEN_UP = (
    PROJECT_ROOT
    / "roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/given_up"
)


def inherited(call: list[str], environment: dict[str, str], fed: str, end: str) -> dict:
    """
    Args:
        call: the program that ``kubectl exec`` starts in a pod.
        environment: its variables. ``STARTED`` is the file that it makes as soon
            as it does what may be given up.
        fed: what it reads. Its input stays open after that.
        end: ``itself`` when it ends alone, ``input`` when its input ends
            before, ``killed`` when the runtime kills it and its input ends
            after that. The runtime does either when the caller is gone.

    Returns:
        How the program ended, what it said, and how the processes ended that it
        left to process 1. The caller of this function is process 1 here, so it
        has to be a process of its own.
    """
    ctypes.CDLL(None, use_errno=True).prctl(SUBREAPER, 1, 0, 0, 0)
    with subprocess.Popen(
        call, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as run:
        run.stdin.write(fed)
        run.stdin.flush()
        if end != "itself":
            while run.poll() is None and not Path(environment["STARTED"]).exists():
                time.sleep(0.02)
            if end == "killed":
                run.kill()
                time.sleep(0.2)
            run.stdin.close()
        said = run.stdout.read()
        code = run.wait()
    left = []
    while True:
        try:
            _, state = os.wait()
        except ChildProcessError:
            return {"code": code, "said": said, "left": left}
        left.append(os.waitstatus_to_exitcode(state))


class PodCase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def run_in_pod(
        self, call: list[str], *, end: str, fed: str = "", **more: str
    ) -> dict:
        """
        Args:
            call: the program.
            end: how it ends, see :func:`inherited`.
            fed: what it reads.
            more: variables of the pod.
        """
        started = self.folder / "started"
        started.unlink(missing_ok=True)
        path = f"{GIVEN_UP}{os.pathsep}{os.environ['PATH']}"
        pod = {**os.environ, "PATH": path, "STARTED": str(started), **more}
        given = [call, pod, fed, end]
        begun = time.monotonic()
        done = subprocess.run(
            [sys.executable, __file__, "--as-process-1"],
            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
            input=json.dumps(given),
            capture_output=True,
            text=True,
            check=True,
            timeout=100,
        )
        self.assertLess(time.monotonic() - begun, 30)
        self.assertEqual(started.exists(), end != "itself")
        result = json.loads(done.stdout)
        self.assertLessEqual({*result.pop("left")}, HARMLESS)
        return result


class TestWhileAwaited(PodCase):
    def awaited(self, shell: str, text: str, *more: str, end: str) -> dict:
        """
        Args:
            shell: the shell of the pod.
            text: the program.
            more: its arguments.
            end: how it ends.
        """
        call = [shell, "-c", program(WHILE_AWAITED), shell, text, *more]
        return self.run_in_pod(call, end=end)

    def test_the_output_and_the_code_are_those_of_the_program(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                done = self.awaited(shell, 'echo "$1"; exit 3', "a dump", end="itself")
                self.assertEqual({"code": 3, "said": "a dump\n"}, done)

    def test_a_program_nobody_waits_for_ends_and_harms_no_process_1(self) -> None:
        for shell in SHELLS:
            for end in ("input", "killed"):
                with self.subTest(shell=shell, end=end):
                    done = self.awaited(shell, f"{START}; exec sleep 50", end=end)
                    self.assertNotEqual(0, done["code"])


class TestRestoreThatIsGivenUp(PodCase):
    def test_the_replay_of_postgres_harms_no_process_1(self) -> None:
        for name, arguments in (
            ("replay/postgres.sh", ("sum", "fresh", "old", "prepare", "drop")),
            (
                "replay/central/postgres.sh",
                ("sum", "demo", "fresh", "old", "own", "prepare", "extend", "drop"),
            ),
        ):
            for end in ("input", "killed"):
                with self.subTest(program=name, end=end):
                    done = self.run_in_pod(
                        ["bash", "-c", program(name), "bash", *arguments],
                        fed="LOAD\n",
                        end=end,
                        POSTGRES_USER="demo",
                    )
                    self.assertNotEqual(0, done["code"])

    def test_the_swap_of_mariadb_ends_and_leaves_no_file(self) -> None:
        sql = self.folder / "sql"
        for end in ("input", "killed"):
            with self.subTest(end=end):
                sql.write_text("SELECT 1;\n")
                done = self.run_in_pod(
                    ["bash", "-c", program("swap/mariadb.sh"), "bash", str(sql)],
                    end=end,
                    MYSQL_ROOT_PASSWORD="demo",
                )
                self.assertNotEqual(0, done["code"])
                self.assertFalse(sql.exists())


if __name__ == "__main__":
    if sys.argv[1:] == ["--as-process-1"]:
        print(json.dumps(inherited(*json.load(sys.stdin))))
    else:
        unittest.main()
