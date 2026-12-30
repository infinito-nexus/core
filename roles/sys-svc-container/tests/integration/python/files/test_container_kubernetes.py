# covers: roles/sys-svc-container/files/python/container_kubernetes.py roles/sys-svc-container/files/python/container_kubernetes_input.py roles/sys-svc-container/files/shell/container_kubernetes.sh roles/sys-svc-container/files/shell/container_kubernetes_input.sh roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/files/python/container.py utils/kubernetes/model.py
"""The container wrapper on pods, against a kubectl that runs the command here."""

from __future__ import annotations

import json
import os
import subprocess
import time
import unittest
from pathlib import Path

from utils.kubernetes.model import SERVICE_LABEL

from ._pods import KUBECTL, Pods, daemon_set, deployment, job, pod

FIXTURES = Path(__file__).parent / "fixtures"
LOSSY_EXEC = str(FIXTURES / "_lossy_exec.py")
CLOSED = ("sh", "-c", 'exec "$@" <&-', "sh")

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


class TestExec(Pods, unittest.TestCase):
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

    def test_an_early_end_of_the_input_loses_nothing(self) -> None:
        data = bytes(range(256)) * 700
        for given in (b"", b"short", data):
            for options, wanted in (
                (["-i"], given),
                (["-i", "-e", "GIVEN=1"], given),
                (["-e", "GIVEN=1"], b""),
            ):
                with self.subTest(options=options, size=len(given)):
                    done = self.container(
                        "exec",
                        *options,
                        "web-app-x/app",
                        "cat",
                        data=given,
                        KUBECTL_THROUGH=LOSSY_EXEC,
                    )
                    self.assertEqual(
                        (0, True), (done.returncode, done.stdout == wanted), done.stderr
                    )

    def test_the_exit_code_of_a_command_that_leaves_its_input_arrives(self) -> None:
        done = self.container(
            "exec", "-i", "web-app-x/app", "sh", "-c", "exit 7", data=b"x" * 200000
        )
        self.assertEqual(7, done.returncode, done.stderr)

    def test_a_command_does_not_wait_for_an_input_it_never_reads(self) -> None:
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        for options in (["-i"], ["-i", "-e", "GIVEN=1"]):
            with self.subTest(options):
                done = self.container(
                    "exec", *options, "web-app-x/app", "echo", "done", stdin=reader
                )
                self.assertEqual((0, b"done\n"), (done.returncode, done.stdout))

    def test_a_line_typed_on_a_terminal_arrives_before_the_input_ends(self) -> None:
        keyboard, terminal = os.openpty()
        self.addCleanup(os.close, keyboard)
        self.addCleanup(os.close, terminal)
        for options in (["-i"], ["-i", "-e", "GIVEN=1"]):
            with self.subTest(options):
                os.write(keyboard, b"typed\n")
                done = self.container(
                    "exec",
                    *options,
                    "web-app-x/app",
                    "sh",
                    "-c",
                    'read -r line; echo "$line"',
                    stdin=terminal,
                )
                self.assertEqual((0, b"typed\n"), (done.returncode, done.stdout))

    def test_the_input_ends_for_a_sed_that_reads_ahead(self) -> None:
        tools = self.programs(sed=FIXTURES / "_sed_ahead.py")
        for given in (b"", b"line", b"x" * 200000):
            with self.subTest(size=len(given)):
                done = self.container(
                    "exec",
                    "-i",
                    "web-app-x/app",
                    "cat",
                    data=given,
                    KUBECTL_PATH=f"{tools}:{os.environ['PATH']}",
                )
                self.assertEqual((0, given), (done.returncode, done.stdout))

    def test_nothing_but_the_command_speaks(self) -> None:
        done = self.container(
            "exec", "-i", "web-app-x/app", "echo", "done", data=b"x" * 200000
        )
        self.assertEqual((b"done\n", b""), (done.stdout, done.stderr))

    def programs(self, **programs: str | Path) -> str:
        """
        Args:
            programs: the file behind each name.

        Returns:
            A folder that holds these programs and nothing else.
        """
        tools = self.folder / "tools"
        tools.mkdir()
        for name, target in programs.items():
            (tools / name).symlink_to(target)
        return str(tools)

    def test_an_image_without_the_tools_is_named(self) -> None:
        done = self.container(
            "exec",
            "-i",
            "web-app-x/app",
            "echo",
            "no",
            data=b"line",
            KUBECTL_PATH=self.programs(sh="/bin/sh"),
        )
        self.assertEqual((126, b""), (done.returncode, done.stdout))
        self.assertIn(b"web-app-x/app needs base64 and sed", done.stderr)

    def test_a_variable_alone_needs_nothing_but_a_shell(self) -> None:
        done = self.container(
            "exec",
            "-e",
            "GIVEN=1",
            "web-app-x/app",
            "sh",
            "-c",
            'echo "$GIVEN"',
            KUBECTL_PATH=self.programs(sh="/bin/sh"),
        )
        self.assertEqual((0, b"1\n", b""), (done.returncode, done.stdout, done.stderr))

    def test_a_command_is_a_program_and_no_word_of_the_shell(self) -> None:
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        done = self.container("exec", "-i", "web-app-x/app", "exit", "3", stdin=reader)
        self.assertEqual(127, done.returncode, done.stderr)

    def test_an_input_that_breaks_off_is_no_success(self) -> None:
        broken = os.open("/proc/self/mem", os.O_RDONLY)
        self.addCleanup(os.close, broken)
        for options in (["-i"], ["-i", "-e", "GIVEN=1"]):
            with self.subTest(options):
                done = self.container(
                    "exec", *options, "web-app-x/app", "cat", stdin=broken
                )
                self.assertNotEqual(0, done.returncode)
                self.assertIn(b"the input broke off", done.stderr)

    def test_a_value_arrives_and_stays_out_of_the_command_line(self) -> None:
        value = "a b\\n'$HOME'%s\n--\nsecond\n"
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


class TestInspect(Pods, unittest.TestCase):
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

    def test_a_missing_role_fails_as_docker_does(self) -> None:
        for nothing in ("", json.dumps({"kind": "List", "items": []})):
            with self.subTest(nothing):
                self.answer.write_text(nothing)
                done = self.container("exec", "web-app-x/app", "echo", "no")
                self.assertEqual((1, b""), (done.returncode, done.stdout))
                self.assertIn(b"No such container: web-app-x/app", done.stderr)

    def test_without_a_format_it_shows_the_workload(self) -> None:
        done = self.container("inspect", "--type", "container", "web-app-x/app")
        self.assertEqual(deployment(), json.loads(done.stdout))


class TestOnePodPerServer(Pods, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.answer.write_text(json.dumps(daemon_set()))
        self.run_on(pod("app-a"), pod("app-b"))

    def test_it_asks_for_both_kinds_and_for_its_own_pods_only(self) -> None:
        self.container("exec", "web-app-x/app", "true")
        labels = "role=web-app-x,service=app"
        self.assertEqual(
            [
                f"get --namespace web-app-x {wanted} --ignore-not-found --output json"
                for wanted in (
                    "deployment/app daemonset/app",
                    f"pods --selector {labels}",
                )
            ],
            self.asked(),
        )

    def test_a_signal_ends_it_with_the_code_of_a_shell(self) -> None:
        done = self.container("exec", "web-app-x/app", "sh", "-c", "kill -9 $$")
        self.assertEqual(137, done.returncode)

    def test_the_time_limit_ends_kubectl_as_well(self) -> None:
        hangs = "#!/bin/sh\nexec sleep 20\n"
        for name, kubectl in (("exec", KUBECTL), ("get", hangs)):
            with self.subTest(name):
                self.program("kubectl", kubectl)
                start = time.monotonic()
                done = self.container(
                    "exec", "web-app-x/app", "sleep", "20", CONTAINER_EXEC_TIMEOUT="1"
                )
                self.assertEqual(124, done.returncode, done.stderr)
                self.assertLess(time.monotonic() - start, 15)

    def test_a_command_reaches_the_pod_of_every_server(self) -> None:
        done = self.container("exec", "web-app-x/app", "echo", "reloaded")
        self.assertEqual((0, b"reloaded\n" * 2), (done.returncode, done.stdout))
        self.assertEqual(
            [
                "exec --namespace web-app-x pod/app-a -- echo reloaded",
                "exec --namespace web-app-x pod/app-b -- echo reloaded",
            ],
            self.called(),
        )

    def test_every_pod_gets_the_variables_and_the_whole_input(self) -> None:
        done = self.container(
            "exec",
            "-i",
            "-e",
            "GIVEN=1",
            "web-app-x/app",
            "sh",
            "-c",
            'printf "%s" "$GIVEN"; cat',
            data=b"line\n",
        )
        self.assertEqual(b"1line\n" * 2, done.stdout, done.stderr)

    def test_an_early_end_of_the_input_loses_nothing_in_any_pod(self) -> None:
        done = self.container(
            "exec",
            "-i",
            "web-app-x/app",
            "cat",
            data=b"line\n",
            KUBECTL_THROUGH=LOSSY_EXEC,
        )
        self.assertEqual((0, b"line\n" * 2), (done.returncode, done.stdout))

    def test_a_closed_input_reaches_every_pod_as_an_empty_one(self) -> None:
        for options in (["-i"], ["-e", "GIVEN=1"]):
            with self.subTest(options):
                done = self.container(
                    "exec",
                    *options,
                    "web-app-x/app",
                    "sh",
                    "-c",
                    "cat; echo done",
                    stdin=subprocess.DEVNULL,
                    through=CLOSED,
                )
                self.assertEqual((0, b"done\n" * 2), (done.returncode, done.stdout))

    def test_the_first_pod_that_fails_ends_it(self) -> None:
        done = self.container("exec", "web-app-x/app", "sh", "-c", "exit 7")
        self.assertEqual((7, 1), (done.returncode, len(self.called())))

    def test_a_pod_that_ends_or_waits_is_left_out(self) -> None:
        self.run_on(
            pod("app-old", deletionTimestamp="2026-12-24T00:00:00Z"),
            pod("app-new", state="waiting"),
            pod("app-b"),
        )
        done = self.container("exec", "web-app-x/app", "true")
        self.assertIn(b"left out, its container is not up: app-new\n", done.stderr)
        self.assertNotIn(b"is not running", done.stderr)
        self.assertEqual(
            ["exec --namespace web-app-x pod/app-b -- true"], self.called()
        )

    def test_without_a_running_pod_it_says_what_docker_says(self) -> None:
        for workload in (daemon_set(), deployment()):
            for pods in ([], [pod("app-a", state="waiting")]):
                with self.subTest(workload["kind"], pods=pods):
                    self.answer.write_text(json.dumps(workload))
                    self.run_on(*pods)
                    done = self.container("exec", "web-app-x/app", "true")
                    self.assertEqual(1, done.returncode)
                    self.assertIn(b"is not running", done.stderr)

    def test_it_is_healthy_when_every_server_runs_the_newest(self) -> None:
        for status, wanted in (
            ({}, "healthy"),
            ({"numberAvailable": 1}, "starting"),
            ({"updatedNumberScheduled": 1}, "starting"),
            ({"desiredNumberScheduled": 0}, "starting"),
        ):
            with self.subTest(status):
                self.answer.write_text(json.dumps(daemon_set(**status)))
                done = self.container(
                    "inspect",
                    "--type=container",
                    "--format={{.State.Health.Status}}",
                    "web-app-x/app",
                )
                self.assertEqual(wanted, done.stdout.decode().strip())

    def test_the_logs_of_every_server_are_shown(self) -> None:
        self.container("logs", "web-app-x/app")
        self.assertEqual(
            ["logs --all-pods --namespace web-app-x daemonset/app"], self.called()
        )


class TestOneShot(Pods, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.answer.write_text("")
        self.run_jobs(
            job("app-0a", "2026-12-23T00:00:00Z", failed=1, conditions=["Failed"]),
            job("app-1b", "2026-12-24T00:00:00Z", succeeded=1, conditions=["Complete"]),
        )

    def run_jobs(self, *jobs: dict) -> None:
        self.jobs.write_text(json.dumps({"kind": "List", "items": jobs}))

    def test_it_is_found_by_the_label_every_object_of_a_service_carries(self) -> None:
        self.container("logs", "web-app-x/app")
        self.assertEqual(
            f"get --namespace web-app-x jobs --selector {SERVICE_LABEL}=app "
            "--ignore-not-found --output json",
            self.asked()[-1],
        )

    def test_the_log_of_the_newest_one_is_shown(self) -> None:
        for target in ("web-app-x/app", "app.web-app-x.svc"):
            with self.subTest(target):
                self.log.write_text("")
                done = self.container("logs", "--tail", "5", target)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(
                    ["logs --tail=5 --namespace web-app-x job/app-1b"], self.called()
                )

    def test_its_state_is_the_one_of_a_container_that_ends(self) -> None:
        wanted = "{{.State.Status}} {{.State.Running}} {{.State.Restarting}}"
        for status, state in (
            ({"succeeded": 1, "conditions": ["Complete"]}, "exited false false"),
            ({"failed": 7, "conditions": ["Failed"]}, "exited false false"),
            ({"active": 1}, "running true false"),
            (
                {"active": 1, "conditions": ["Complete"], "met": "False"},
                "running true false",
            ),
            ({"conditions": ["Suspended"]}, "created false false"),
        ):
            with self.subTest(status):
                self.run_jobs(job("app-1b", "2026-12-24T00:00:00Z", **status))
                done = self.container(
                    "inspect", "--type=container", f"--format={wanted}", "web-app-x/app"
                )
                self.assertEqual(
                    (0, state), (done.returncode, done.stdout.decode().strip())
                )

    def test_it_has_no_health(self) -> None:
        done = self.container(
            "inspect",
            "--type=container",
            "--format={{.State.Health.Status}}",
            "web-app-x/app",
        )
        self.assertEqual((2, b""), (done.returncode, done.stdout))

    def test_a_call_that_needs_a_container_that_stays_says_why_not(self) -> None:
        for call in (
            ("exec", "web-app-x/app", "true"),
            ("restart", "web-app-x/app"),
            ("service", "update", "--force", "app.web-app-x.svc"),
        ):
            with self.subTest(call):
                done = self.container(*call)
                self.assertEqual((1, b""), (done.returncode, done.stdout))
                self.assertIn(b"runs once and ends", done.stderr)
                self.assertIn(b"container logs", done.stderr)
                self.assertNotIn(b"No such container", done.stderr)
        self.assertEqual([], self.called())


class TestLogsAndRestart(Pods, unittest.TestCase):
    def test_the_limits_of_a_log_arrive(self) -> None:
        done = self.container("logs", "--since", "10m", "--tail=5", "web-app-x/app")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            ["logs --since=10m --tail=5 --namespace web-app-x deployment/app"],
            self.called(),
        )

    def test_a_log_since_a_unix_time_is_asked_for_by_its_date(self) -> None:
        for given in ("1731442394", "1731442394.75"):
            with self.subTest(since=given):
                done = self.container("logs", "--since", given, "web-app-x/app")
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(
                    "logs --since-time=2024-11-12T20:13:14Z"
                    " --namespace web-app-x deployment/app",
                    self.called()[-1],
                )

    def test_a_restart_returns_when_every_pod_is_back(self) -> None:
        done = self.container("restart", "web-app-x/app", "web-app-x/app")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            [
                "rollout restart --namespace web-app-x deployment/app",
                "rollout restart --namespace web-app-x deployment/app",
                "rollout status --namespace web-app-x deployment/app --timeout 10m",
                "rollout status --namespace web-app-x deployment/app --timeout 10m",
            ],
            self.called(),
        )

    def test_a_forced_update_of_a_service_is_a_restart(self) -> None:
        done = self.container("service", "update", "--force", "web-app-x/app")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            [
                "rollout restart --namespace web-app-x deployment/app",
                "rollout status --namespace web-app-x deployment/app --timeout 10m",
            ],
            self.called(),
        )

    def test_the_host_of_a_service_names_its_pods_as_well(self) -> None:
        for call in (
            ("restart", "app.web-app-x.svc"),
            ("service", "update", "--force", "app.web-app-x.svc"),
            ("service", "update", "app.web-app-x.svc", "--force"),
        ):
            with self.subTest(call):
                self.log.write_text("")
                done = self.container(*call)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(
                    "rollout restart --namespace web-app-x deployment/app",
                    self.called()[0],
                )
                self.assertIn(" deployment/app daemonset/app ", self.asked()[0])

    def test_a_detached_update_does_not_wait(self) -> None:
        self.container("service", "update", "--detach", "--force", "web-app-x/app")
        self.assertEqual(
            ["rollout restart --namespace web-app-x deployment/app"], self.called()
        )

    def test_an_image_of_a_swarm_service_is_no_pod(self) -> None:
        self.program("docker", '#!/bin/sh\necho "docker $*"\n')
        for call in (
            ("service", "create", "--name", "job", "library/image"),
            ("service", "update", "--force", "--image", "library/image", "x_app"),
            ("service", "update", "x_app", "--image", "library/image"),
            ("service", "ps", "x_app", "--no-trunc"),
        ):
            with self.subTest(call):
                done = self.container(*call)
                self.assertEqual(f"docker {' '.join(call)}\n".encode(), done.stdout)

    def test_what_a_pod_cannot_do_is_refused(self) -> None:
        for call in (
            ("service", "ps", "web-app-x/app", "--no-trunc"),
            ("service", "inspect", "app.web-app-x.svc"),
            ("service", "rm", "web-app-x/app"),
            ("service", "update", "--image", "an:1", "web-app-x/app"),
            ("stop", "web-app-x/app"),
            ("start", "web-app-x/app"),
            ("kill", "--signal", "HUP", "web-app-x/app"),
            ("rm", "-f", "web-app-x/app"),
        ):
            with self.subTest(call):
                done = self.container(*call)
                self.assertEqual(2, done.returncode, done.stderr)
                self.assertIn(b"[container]", done.stderr)
        self.assertFalse(self.log.exists())

    def test_a_pod_that_does_not_come_back_fails_the_restart(self) -> None:
        for step in ("restart", "status"):
            with self.subTest(step):
                done = self.container("restart", "web-app-x/app", KUBECTL_FAILS=step)
                self.assertNotEqual(0, done.returncode)


if __name__ == "__main__":
    unittest.main()
