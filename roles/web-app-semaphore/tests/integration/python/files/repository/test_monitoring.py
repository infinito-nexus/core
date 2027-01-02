from __future__ import annotations

import importlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

_fake = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.monitoring._fake_monitoring"
)
ID = _fake.ID
SHELL = _fake.SHELL
env = _fake.env
restore_default_sigint = importlib.import_module(
    "roles.web-app-semaphore.tests.integration.python.files._script_shims"
).restore_default_sigint

FIXTURES = (
    PROJECT_ROOT
    / "roles/web-app-semaphore/tests/integration/python/files/fixtures/monitoring"
)
STUB = FIXTURES / "stub.sh"
FINISH = FIXTURES / "finish.sh"
STUBBED = ("python3", "ansible", "ansible-inventory", "git")
KEPT = (
    "plan",
    "preflight",
    "secrets",
    "checkmk",
    "prometheus",
    "push",
    "settle",
    "keep",
    "result",
    "refuse",
)
TAKE_BACK = 3
TAKEN_BACK = ["plan", "secrets", "prometheus", "push", "checkmk"]
UNDO = ["keep", *(f"undo-remove-{step}" for step in TAKEN_BACK)]


def run_shell(
    action="apply",
    fail="",
    fail_code=1,
    signal_at="",
    keep=TAKE_BACK,
    merged=False,
    settings=None,
    calls=None,
    **stub,
):
    """Args:
    action: MONITOR_ACTION.
    fail: the step whose first call the stand-in fails, none if empty.
    fail_code: the exit code of that failing call.
    signal_at: ``<step>:<signal>``, the step whose call sends the shell that
        signal, none if empty.
    keep: the exit code of ``monitor.py keep``.
    merged: whether stderr joins stdout, as Semaphore records a task.
    settings: settings of the task environment to replace, none if None.
    calls: a list that gets the arguments of every ansible call, unused if None.
    stub: ``LINK``, a symlink the cloned inventory holds.

    Returns:
        The exit code, stderr (the whole output when ``merged``) and the
        steps ``monitoring.sh`` ran, each
        ``monitor.py`` command by name, every other helper by its file
        name, ``list-hosts``, ``copy`` and ``push`` for ansible and
        ``git-<command>`` for git; a step run with MONITOR_UNDO=1 as
        ``undo-<MONITOR_ACTION>-<step>``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stubs = root / "bin"
        checkout = root / "checkout"
        for directory in (stubs, checkout, root / "home"):
            directory.mkdir()
        for name in STUBBED:
            (stubs / name).symlink_to(STUB)
        (checkout / "devices.yml").write_text("all: {}\n", encoding="utf-8")
        record = root / "steps"
        at, _, signal = signal_at.partition(":")
        done = subprocess.run(
            ["bash", str(SHELL)],
            cwd=checkout,
            env={
                **env(action, **(settings or {})),
                "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(root / "home"),
                "RECORD": str(record),
                "FAIL": fail,
                "FAIL_CODE": str(fail_code),
                "KEEP": str(keep),
                "SIGNAL_AT": at,
                "SIGNAL": signal,
                "LINK": stub.get("LINK", ""),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merged else subprocess.PIPE,
            text=True,
            check=False,
            preexec_fn=restore_default_sigint,
        )
        steps = []
        if record.exists():
            written = record.read_text("utf-8")  # nocheck: cache-read tempdir
            steps = written.split()
        if calls is not None:
            asked = Path(f"{record}.ansible")
            calls += asked.read_text("utf-8").splitlines()  # nocheck: cache-read tempdir  # fmt: skip
    return done.returncode, done.stdout if merged else done.stderr, steps


def writes(steps):
    """Args:
    steps: the steps of ``run_shell``.

    Returns:
        Those that plan, check, write, settle, report or refuse, in order,
        an undo's as ``undo-<MONITOR_ACTION>-<step>``.
    """
    return [step for step in steps if step.removeprefix("undo-remove-") in KEPT]


class TestTheShellRefusals(unittest.TestCase):
    def shell(self, environment):
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run(
                ["bash", str(SHELL)],
                cwd=tmp,
                env={"PATH": os.environ["PATH"], "HOME": tmp, **environment},
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(run.returncode, 2, run.stderr)
        return json.loads(run.stdout.splitlines()[-1])

    def test_a_refusal_inside_a_command_substitution_ends_on_the_refusal_line(
        self,
    ) -> None:
        self.assertEqual(
            self.shell(env()),
            {
                "workspace": ID,
                "refused": "the inventory repository holds no devices.yml",
            },
        )

    def test_a_missing_setting_refuses_with_the_refusal_line_before_any_write(
        self,
    ) -> None:
        for key in (
            "BAO_ADDR",
            "BAO_CACERT",
            "INFINITO_SRC_DIR",
            "DEPLOY_KNOWN_HOSTS",
            "SEMAPHORE_JWT",
        ):
            with self.subTest(key=key):
                environment = env()
                del environment[key]
                self.assertEqual(
                    self.shell(environment),
                    {"workspace": ID, "refused": f"{key} is unset"},
                )

    def test_an_inherited_undo_flag_refuses_before_any_write(self) -> None:
        for action in ("remove", "apply"):
            with self.subTest(action=action):
                self.assertEqual(
                    self.shell(
                        {**env(), "MONITOR_ACTION": action, "MONITOR_UNDO": "1"}
                    ),
                    {
                        "workspace": ID,
                        "refused": "MONITOR_UNDO is not taken by this action",
                    },
                )


class TestThePreflight(unittest.TestCase):
    def test_the_shell_runs_every_refusal_before_any_write(self) -> None:
        for action, order in (
            ("apply", ["secrets", "checkmk", "prometheus", "push", "settle"]),
            ("remove", ["checkmk", "secrets", "prometheus", "push"]),
        ):
            with self.subTest(action=action):
                code, stderr, steps = run_shell(action)
                self.assertEqual(code, 0, stderr)
                self.assertEqual(writes(steps), ["plan", "preflight", *order, "result"])
                for refused in ("plan", "preflight"):
                    code, _, steps = run_shell(action, fail=refused, fail_code=2)
                    self.assertEqual(code, 2)
                    self.assertEqual(writes(steps)[-1], refused)
                    self.assertEqual(writes(steps).count("plan"), 1)

    def test_the_shell_settles_after_every_apply_write_and_undoes_a_claimed_host(
        self,
    ) -> None:
        applied = ["plan", "preflight", "secrets", "checkmk", "prometheus", "push"]
        for failing in ("secrets", "checkmk", "push", "settle"):
            with self.subTest(failing=failing):
                ran = [*applied, "settle"][: [*applied, "settle"].index(failing) + 1]
                code, _, steps = run_shell(fail=failing)
                self.assertEqual((code, writes(steps)), (1, [*ran, *UNDO]))
        code, stderr, steps = run_shell(fail="settle", fail_code=3)
        self.assertEqual(
            (code, writes(steps)), (2, [*applied, "settle", "refuse", *UNDO])
        )
        self.assertIn("was released in", stderr)
        code, _, steps = run_shell(fail="result")
        self.assertEqual((code, writes(steps)), (1, [*applied, "settle", "result"]))
        for signal, status in (("TERM", 143), ("HUP", 129), ("INT", 130)):
            with self.subTest(signal=signal):
                code, stderr, steps = run_shell(signal_at=f"checkmk:{signal}")
                self.assertEqual(
                    (code, writes(steps)),
                    (status, ["plan", "preflight", "secrets", "checkmk", *UNDO]),
                )
                self.assertIn("interrupted while applying target", stderr)

    def test_a_failed_apply_of_a_monitored_host_keeps_its_monitoring(self) -> None:
        for failing in ("secrets", "checkmk", "push", "settle"):
            with self.subTest(failing=failing):
                code, stderr, steps = run_shell(fail=failing, keep=0)
                self.assertEqual((code, writes(steps)[-2:]), (1, [failing, "keep"]))
                self.assertIn("the monitoring an earlier apply set up stays", stderr)
        code, _, steps = run_shell(signal_at="checkmk:TERM", keep=0)
        self.assertEqual((code, writes(steps)[-1]), (143, "keep"))

    def test_the_result_line_ends_the_output_whatever_ran_after_it(self) -> None:
        released = (
            f"host target was released in ws-{ID}, or ws-{ID} destroyed, while this "
            "apply ran: its Checkmk host, scrape file and records are removed again"
        )
        unsettled = (
            "the failed apply of target could not be settled: the monitoring an "
            "earlier apply set up stays, check the pending changes of Checkmk and "
            "run monitoring apply for target again"
        )
        refused = json.dumps({"refused": released})
        for run, code, last in (
            ({}, 0, '{"host": "target"}'),
            ({"fail": "settle", "fail_code": 3}, 2, refused),
            ({"fail": "settle", "fail_code": 3, "keep": 0}, 2, refused),
            ({"fail": "secrets", "fail_code": 2}, 2, "secrets failed here"),
            ({"fail": "secrets", "fail_code": 2, "keep": 0}, 2, "secrets failed here"),
            ({"fail": "push", "keep": 1}, 4, json.dumps({"refused": unsettled})),
        ):
            with self.subTest(**run):
                ended, output, _ = run_shell(merged=True, **run)
                self.assertEqual((ended, output.splitlines()[-1]), (code, last))

    def test_a_kept_monitoring_that_could_not_be_settled_is_named(self) -> None:
        for answer in (1, 2):
            with self.subTest(answer=answer):
                code, stderr, steps = run_shell(fail="push", keep=answer)
                self.assertEqual(
                    (code, writes(steps)[-3:]), (4, ["push", "keep", "refuse"])
                )
                self.assertIn("could not be settled", stderr)

    def test_every_call_reaches_the_host_prometheus_runs_on_in_its_mode(self) -> None:
        for mode, service, host in (
            ("compose", "prometheus", "web-app-prometheus[0]"),
            ("swarm", "prometheus_prometheus", "svc-swarm-manager[0]"),
        ):
            for action in ("apply", "remove"):
                with self.subTest(mode=mode, action=action):
                    calls = []
                    code, stderr, _ = run_shell(
                        action,
                        settings={
                            "MONITOR_PROMETHEUS_MODE": mode,
                            "MONITOR_PROMETHEUS_SERVICE": service,
                        },
                        calls=calls,
                    )
                    self.assertEqual(code, 0, stderr)
                    self.assertEqual({call.split()[0] for call in calls}, {host})
                    (pushed,) = [
                        call for call in calls if "prometheus_instances.py" in call
                    ]
                    self.assertTrue(
                        pushed.endswith(
                            f" --mode {mode} --service {service} --port 9090"
                        ),
                        pushed,
                    )

    def test_a_failing_push_is_a_failure_that_shows_its_cause(self) -> None:
        for action in ("remove", "apply"):
            for failing in ("copy", "push"):
                with self.subTest(action=action, failing=failing):
                    code, stderr, _ = run_shell(action, fail=failing, fail_code=2)
                    self.assertEqual(code, 1)
                    self.assertIn(f"{failing} failed here", stderr)

    def finish(self, applied, fail="", signal="", signal_at=""):
        """Args:
        applied: whether the run holds apply writes no settle confirmed.
        fail: the ``monitor.py`` command the stand-in fails, none if empty.
        signal: the signal the shell ends with, a failing command if empty.
        signal_at: the ``monitor.py`` command during which the stand-in
            sends the shell a TERM, none if empty.

        Returns:
            The exit code, stderr and the steps run of ``FINISH``, a shell
            with ``undo_apply``, ``finish`` and the traps of ``monitoring.sh``.
        """
        text = read_text(str(SHELL))
        start = text.index("undo_apply() {")
        functions = text[start : text.index("\n}\n", text.index("finish() {")) + 3]
        traps = "\n".join(
            line for line in text.splitlines() if line.startswith("trap ")
        )
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "steps"
            held = Path(tmp) / "functions.sh"
            held.write_text(f"{functions}{traps}\n", encoding="utf-8")
            done = subprocess.run(
                [
                    "bash",
                    str(FINISH),
                    str(held),
                    str(Path(tmp) / "work"),
                    "1" if applied else "0",
                    signal,
                ],
                env={
                    "PATH": os.environ["PATH"],
                    "RECORD": str(record),
                    "FAIL": fail,
                    "KEEP": str(TAKE_BACK),
                    "SIGNAL_AT": signal_at,
                },
                capture_output=True,
                text=True,
                check=False,
                preexec_fn=restore_default_sigint,
            )
            steps = []
            if record.exists():
                written = record.read_text("utf-8")  # nocheck: cache-read tempdir
                steps = written.split()
        return done.returncode, done.stderr, steps

    def test_a_failure_after_the_apply_writes_takes_them_back(self) -> None:
        code, _, steps = self.finish(True)
        self.assertEqual(code, 1)
        self.assertEqual(steps, ["keep", *TAKEN_BACK])

    def test_a_failure_before_the_apply_writes_takes_nothing_back(self) -> None:
        self.assertEqual(self.finish(False), (1, "", []))

    def test_a_failing_undo_exits_4_and_names_what_is_left(self) -> None:
        code, stderr, steps = self.finish(True, fail="secrets")
        self.assertEqual(code, 4)
        self.assertIn("left its token, digest and agent key behind", stderr)
        self.assertIn("run monitoring remove for target", stderr)
        self.assertEqual(steps, ["keep", *TAKEN_BACK, "refuse"])
        code, stderr, steps = self.finish(True, fail="checkmk")
        self.assertEqual(code, 4)
        self.assertIn("left its Checkmk host behind", stderr)
        self.assertEqual(steps, ["keep", *TAKEN_BACK, "refuse"])

    def test_a_second_term_during_the_undo_never_cuts_it_short(self) -> None:
        for signal, status in (("", 1), ("TERM", 143)):
            with self.subTest(signal=signal):
                code, _, steps = self.finish(True, signal=signal, signal_at="secrets")
                self.assertEqual(code, status)
                self.assertEqual(steps, ["keep", *TAKEN_BACK])

    def test_a_signal_takes_the_apply_back_and_keeps_its_exit_status(self) -> None:
        for signal, status in (("TERM", 143), ("HUP", 129), ("INT", 130)):
            with self.subTest(signal=signal):
                code, _, steps = self.finish(True, signal=signal)
                self.assertEqual(code, status)
                self.assertEqual(steps, ["keep", *TAKEN_BACK])
                self.assertEqual(self.finish(False, signal=signal)[::2], (status, []))

    def test_a_signal_whose_undo_leaves_writes_exits_4(self) -> None:
        for signal in ("TERM", "HUP", "INT"):
            with self.subTest(signal=signal):
                code, stderr, steps = self.finish(True, fail="checkmk", signal=signal)
                self.assertEqual(code, 4)
                self.assertIn("left its Checkmk host behind", stderr)
                self.assertEqual(steps[-1], "refuse")

    def test_the_shell_fails_on_a_failing_inventory_and_refuses_symlinks(self) -> None:
        code, _, steps = run_shell(fail="list-hosts")
        self.assertEqual((code, writes(steps)), (1, []))
        self.assertIn("ansible-inventory", run_shell()[2])
        code, stderr, steps = run_shell(LINK="host_vars")
        self.assertEqual((code, writes(steps)), (2, ["refuse"]))
        self.assertIn(
            f"the inventory repository of ws-{ID} holds the symlink host_vars", stderr
        )
        self.assertNotIn("ansible-inventory", steps)


if __name__ == "__main__":
    unittest.main()
