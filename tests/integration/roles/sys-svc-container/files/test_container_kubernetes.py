# covers: roles/sys-svc-container/files/python/container_kubernetes.py roles/sys-svc-container/files/python/container.py
"""The container wrapper on pods, against a kubectl that runs the command here."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SOURCE = PROJECT_ROOT / "roles/sys-svc-container/files/python"
KUBECTL = """#!/bin/sh
{ printf '%s ' "$@" | tr '\\n' ' ' | sed 's/ $//'; echo; } >>"$KUBECTL_LOG"
case "$1" in
  get) cat "$KUBECTL_ANSWER"; exit ;;
  rollout | logs) [ "$2" != "$KUBECTL_FAILS" ]; exit ;;
esac
while [ "$1" != "--" ]; do shift; done
shift
[ -z "$KUBECTL_CUT" ] || exec "$@" </dev/null
exec "$@"
"""
ROOT_ID = """#!/bin/sh
case "$*" in
  -u) echo 0 ;;
  "-u app") echo 1000 ;;
  "-nu app") echo app ;;
  *) exit 1 ;;
esac
"""
SU = """#!/bin/sh
eval "set -- $(getopt -o c:s:l -- "$@")"
while [ "$1" != "--" ]; do
  case "$1" in
    -s) shell=$2; shift 2 ;;
    -c) command=$2; shift 2 ;;
    *) shift ;;
  esac
done
[ "$2" = app ] || exit 1
shift 2
exec "$shell" -c "$command" "$@"
"""


def deployment(**status: int) -> dict:
    ready = {
        "observedGeneration": 2,
        "replicas": 1,
        "updatedReplicas": 1,
        "availableReplicas": 1,
    }
    return {
        "metadata": {"generation": 2},
        "spec": {"replicas": 1},
        "status": ready | status,
    }


class Pods(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.log = self.folder / "kubectl.log"
        self.answer = self.folder / "answer.json"
        for source, name in (
            ("container.py", "container"),
            ("container_kubernetes.py", "container-kubernetes"),
        ):
            shutil.copy(SOURCE / source, self.folder / name)
            (self.folder / name).chmod(0o755)
        self.program("kubectl", KUBECTL)

    def program(self, name: str, text: str) -> None:
        (self.folder / name).write_text(text)
        (self.folder / name).chmod(0o755)

    def container(
        self, *arguments: str, data: bytes = b"", **variables: str
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [str(self.folder / "container"), *arguments],
            input=data,
            capture_output=True,
            check=False,
            timeout=30,
            env={
                "PATH": f"{self.folder}:{os.environ['PATH']}",
                "KUBECTL_LOG": str(self.log),
                "KUBECTL_ANSWER": str(self.answer),
                **variables,
            },
        )

    def called(self) -> list[str]:
        text = self.log.read_text()  # nocheck: cache-read  the test writes it anew
        return text.splitlines()


class TestExec(Pods):
    def test_a_target_with_a_slash_is_the_pod_of_a_role(self) -> None:
        done = self.container("exec", "web-app-x/app", "echo", "hello")
        self.assertEqual((0, b"hello\n"), (done.returncode, done.stdout))
        self.assertEqual(
            ["exec --namespace web-app-x deployment/app -- echo hello"], self.called()
        )

    def test_the_exit_code_arrives(self) -> None:
        done = self.container("exec", "web-app-x/app", "sh", "-c", "exit 7")
        self.assertEqual(7, done.returncode)

    def test_the_input_arrives(self) -> None:
        done = self.container(
            "exec", "-i", "web-app-x/app", "cat", data=b"\x00line\n\xff"
        )
        self.assertEqual(b"\x00line\n\xff", done.stdout)

    def test_a_value_arrives_and_stays_out_of_the_command_line(self) -> None:
        value = "a b\\n'$HOME'%s\nsecond\n"
        done = self.container(
            "exec",
            "-i",
            "-e",
            "GIVEN=" + value,
            "-e",
            "INHERITED",
            "web-app-x/app",
            "sh",
            "-c",
            'printf "%s|%s|" "$GIVEN" "$INHERITED"; cat',
            data=b"\nrest\n",
            INHERITED="from the caller",
        )
        self.assertEqual(
            f"{value}|from the caller|\nrest\n".encode(), done.stdout, done.stderr
        )
        called = "\n".join(self.called())
        self.assertNotIn("second", called)
        self.assertNotIn("from the caller", called)

    def test_a_lost_input_never_runs_the_command_without_its_values(self) -> None:
        done = self.container(
            "exec", "-e", "GIVEN=1", "web-app-x/app", "echo", "no", KUBECTL_CUT="1"
        )
        self.assertEqual((126, b""), (done.returncode, done.stdout))

    def test_a_name_no_shell_takes_is_refused_without_its_value(self) -> None:
        done = self.container(
            "exec", "-e", "my.key=hidden", "web-app-x/app", "echo", "no"
        )
        self.assertEqual((2, b""), (done.returncode, done.stdout))
        self.assertNotIn(b"hidden", done.stderr)
        self.assertFalse(self.log.exists())

    def test_a_value_that_is_no_text_arrives(self) -> None:
        done = self.container(
            "exec",
            "-e",
            "RAW",
            "web-app-x/app",
            "sh",
            "-c",
            'printf %s "$RAW"',
            RAW=os.fsdecode(b"a\xffb"),
        )
        self.assertEqual(b"a\xffb", done.stdout, done.stderr)

    def test_a_folder_is_entered(self) -> None:
        done = self.container("exec", "-w", "/", "web-app-x/app", "pwd")
        self.assertEqual(b"/\n", done.stdout)

    def test_the_user_the_pod_runs_as_needs_no_switch(self) -> None:
        done = self.container(
            "exec", "-u", str(os.getuid()), "web-app-x/app", "echo", "ok"
        )
        self.assertEqual(b"ok\n", done.stdout, done.stderr)

    def test_the_options_of_the_command_stay_its_own_after_a_switch(self) -> None:
        self.program("id", ROOT_ID)
        self.program("su", SU)
        done = self.container(
            "exec",
            "-u",
            "app",
            "-e",
            "GIVEN=kept",
            "web-app-x/app",
            "sh",
            "-c",
            'printf "%s|" "$GIVEN" "$@"',
            "sh",
            "-l",
            "two words",
        )
        self.assertEqual(b"kept|-l|two words|", done.stdout, done.stderr)

    @unittest.skipIf(os.getuid() == 0, "root can switch to every user")
    def test_a_switch_the_pod_cannot_do_names_the_role(self) -> None:
        done = self.container("exec", "--user", "root", "web-app-x/app", "echo", "no")
        self.assertEqual((126, b""), (done.returncode, done.stdout))
        self.assertIn(b"web-app-x/app runs as user", done.stderr)

    def test_an_option_a_pod_does_not_know_is_refused(self) -> None:
        done = self.container("exec", "--privileged", "web-app-x/app", "id")
        self.assertEqual(2, done.returncode)
        self.assertFalse(self.log.exists())


class TestInspect(Pods):
    def state(self, template: str, **status: int) -> str:
        self.answer.write_text(json.dumps(deployment(**status)))
        done = self.container(
            "inspect", "--type", "container", "--format", template, "web-app-x/app"
        )
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout.decode().strip()

    def test_a_ready_pod_answers_like_a_healthy_container(self) -> None:
        self.assertEqual("healthy", self.state("{{.State.Health.Status}}"))
        self.assertEqual(
            "running false true",
            self.state("{{.State.Status}} {{ .State.Restarting }} {{.State.Running}}"),
        )

    def test_a_pod_is_not_healthy_before_its_newest_version_is(self) -> None:
        for name, status in {
            "the cluster has not seen the change": {"observedGeneration": 1},
            "no copy of the new version": {"updatedReplicas": 0},
            "the old copy still runs": {"replicas": 2},
            "the health check fails": {"availableReplicas": 0},
        }.items():
            with self.subTest(name):
                self.assertEqual(
                    "starting", self.state("{{.State.Health.Status}}", **status)
                )

    def test_a_field_without_counterpart_is_refused(self) -> None:
        self.answer.write_text(json.dumps(deployment()))
        done = self.container(
            "inspect", "--type=container", "web-app-x/app", "--format={{.State.Pid}}"
        )
        self.assertEqual((2, b""), (done.returncode, done.stdout))

    def test_a_missing_role_fails(self) -> None:
        done = self.container("inspect", "--type", "container", "web-app-x/app")
        self.assertNotEqual(0, done.returncode)


class TestLogsAndRestart(Pods):
    def test_the_limits_of_a_log_arrive(self) -> None:
        done = self.container("logs", "--since", "10m", "--tail=5", "web-app-x/app")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            ["logs --since=10m --tail=5 --namespace web-app-x deployment/app"],
            self.called(),
        )

    def test_a_restart_returns_when_every_pod_is_back(self) -> None:
        done = self.container("restart", "web-app-x/app", "web-app-x/worker")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            [
                "rollout restart --namespace web-app-x deployment/app",
                "rollout restart --namespace web-app-x deployment/worker",
                "rollout status --namespace web-app-x deployment/app --timeout 10m",
                "rollout status --namespace web-app-x deployment/worker --timeout 10m",
            ],
            self.called(),
        )

    def test_a_pod_that_does_not_come_back_fails_the_restart(self) -> None:
        for step in ("restart", "status"):
            with self.subTest(step):
                done = self.container("restart", "web-app-x/app", KUBECTL_FAILS=step)
                self.assertNotEqual(0, done.returncode)


if __name__ == "__main__":
    unittest.main()
