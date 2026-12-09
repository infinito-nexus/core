from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from ._script_shims import restore_default_sigint
from .monitoring._fake_monitoring import (
    ID,
    LABEL,
    LOGIN,
    RELEASED,
    SHELL,
    FakeBao,
    FakeCheckmk,
    env,
    monitoring,
    planned_for,
    removed_plan,
)

STUB = """#!/bin/sh
name="${0##*/}"
step="${name}"
case "${name}" in
python3)
	if [ "$1" = -I ]; then shift; fi
	step="${1##*/}"
	if [ "${step}" = monitoring.py ]; then step="$2"; fi
	if [ "${step}" = inventory-key ]; then printf 'ws.example.org\\n' >"$4"; fi
	if [ "${step}" = inventory_guard.py ]; then cat >/dev/null; fi
	;;
ansible)
	step=copy
	tree=""
	while [ "$#" -gt 0 ]; do
		case "$1" in
		--list-hosts) step=list-hosts ;;
		-t) step=push tree="$2" ;;
		esac
		shift
	done
	;;
git)
	step="git-$1"
	for last; do :; done
	;;
esac
if [ "${MONITOR_UNDO:-}" = 1 ]; then step="undo-${MONITOR_ACTION}-${step}"; fi
echo "${step}" >>"${RECORD}"
if [ "${step}" = "${SIGNAL_AT}" ]; then kill -"${SIGNAL}" "${PPID}"; fi
if [ "${step}" = "${FAIL}" ] && [ ! -e "${RECORD}.failed" ]; then
	: >"${RECORD}.failed"
	exit "${FAIL_CODE}"
fi
case "${step}" in
list-hosts) printf '  hosts (1):\\n    prometheus\\n' ;;
push) mkdir -p "${tree}" && printf '{}' >"${tree}/prometheus" ;;
ansible-inventory) printf '{}\\n' ;;
git-rev-parse) echo "${INVENTORY_COMMIT}" ;;
git-clone)
	mkdir -p "${last}"
	printf 'all: {}\\n' >"${last}/devices.yml"
	if [ -n "${LINK}" ]; then ln -s devices.yml "${last}/${LINK}"; fi
	;;
esac
"""
STUBBED = ("python3", "ansible", "ansible-inventory", "git")
KEPT = (
    "plan",
    "preflight",
    "secrets",
    "checkmk",
    "prometheus",
    "push",
    "settle",
    "result",
    "refuse",
)
UNDO = [
    f"undo-remove-{step}"
    for step in ("plan", "secrets", "prometheus", "push", "checkmk")
]


def run_shell(action="apply", fail="", fail_code=1, signal_at="", **stub):
    """Args:
    action: MONITOR_ACTION.
    fail: the step whose first call the stand-in fails, none if empty.
    fail_code: the exit code of that failing call.
    signal_at: ``<step>:<signal>``, the step whose call sends the shell that
        signal, none if empty.
    stub: ``LINK``, a symlink the cloned inventory holds.

    Returns:
        The exit code, stderr and the steps ``monitoring.sh`` ran, each
        ``monitoring.py`` command by name, every other helper by its file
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
            (stubs / name).write_text(STUB, encoding="utf-8")
            (stubs / name).chmod(0o755)
        (checkout / "devices.yml").write_text("all: {}\n", encoding="utf-8")
        record = root / "steps"
        at, _, signal = signal_at.partition(":")
        done = subprocess.run(
            ["bash", str(SHELL)],
            cwd=checkout,
            env={
                **env(action),
                "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(root / "home"),
                "RECORD": str(record),
                "FAIL": fail,
                "FAIL_CODE": str(fail_code),
                "SIGNAL_AT": at,
                "SIGNAL": signal,
                "LINK": stub.get("LINK", ""),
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


class TestTheLastLine(unittest.TestCase):
    def test_the_last_line_reports_monitor_host(self) -> None:
        line = monitoring.result_line(
            planned_for(), True, {"changed": False, "kept": True}
        )
        self.assertEqual(
            line,
            json.dumps(
                {"workspace": ID, "host": "target", "checkmk": True, "prometheus": True}
            ),
        )

    def test_remove_reports_false(self) -> None:
        line = monitoring.result_line(
            removed_plan(),
            False,
            {"changed": True, "kept": False},
        )
        self.assertEqual(
            json.loads(line),
            {"workspace": ID, "host": "target", "checkmk": False, "prometheus": False},
        )


class TestThePreflight(unittest.TestCase):
    def preflight(self, bao, site, planned=None):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.json"
            plan.write_text(json.dumps(planned or planned_for()))
            login = Path(tmp) / "login.json"
            code = monitoring.main(
                ["preflight", str(plan), str(login)],
                env(),
                stdout=out,
                api=site,
                bao=(LookupError, bao),
            )
            held = None
            if login.exists():
                written = login.read_text()  # nocheck: cache-read tempdir file
                held = json.loads(written)
        return code, out.getvalue(), held

    def test_a_label_bound_to_another_host_refuses_before_any_write(self) -> None:
        bao = FakeBao({**LOGIN, LABEL: {"host": "other"}})
        site = FakeCheckmk()
        code, out, held = self.preflight(bao, site)
        self.assertEqual(code, 2)
        self.assertEqual(
            json.loads(out)["refused"],
            "DNS_LABEL target is bound to host other, not to target",
        )
        self.assertEqual((bao.writes, site.calls, held), ([], [], None))

    def test_pending_changes_refuse_before_any_openbao_write(self) -> None:
        own = LOGIN["platform/monitoring/checkmk"]["username"]
        for pending, reason in (
            ("cmkadmin", "pending changes of another user"),
            (own, "pending changes of an earlier run"),
        ):
            with self.subTest(reason=reason):
                bao = FakeBao(LOGIN)
                site = FakeCheckmk()
                site.foreign = [pending]
                code, out, held = self.preflight(bao, site)
                self.assertEqual(code, 2)
                self.assertIn(reason, json.loads(out)["refused"])
                self.assertEqual((bao.writes, site.writes(), held), ([], [], None))

    def test_an_apply_on_a_released_host_refuses_at_the_preflight(self) -> None:
        bao = FakeBao({**LOGIN, RELEASED: {"proof": {}, "at": "earlier"}})
        site = FakeCheckmk()
        code, out, held = self.preflight(bao, site)
        self.assertEqual(code, 2)
        self.assertIn("was released in", json.loads(out)["refused"])
        self.assertEqual((bao.writes, site.calls, held), ([], [], None))

    def test_an_empty_tombstone_refuses_at_the_preflight_and_a_denied_read_fails(
        self,
    ) -> None:
        site = FakeCheckmk()
        code, out, held = self.preflight(FakeBao({**LOGIN, RELEASED: {}}), site)
        self.assertEqual(code, 2)
        self.assertIn("was released in", json.loads(out)["refused"])
        bao = FakeBao(LOGIN, failing={RELEASED: 403})
        code, out, held = self.preflight(bao, site)
        self.assertEqual((code, out, held, site.calls), (1, "", None, []))

    def test_negative_control_a_clean_site_hands_the_login_on(self) -> None:
        bao = FakeBao({**LOGIN, LABEL: {"host": "target"}})
        code, out, held = self.preflight(bao, FakeCheckmk())
        self.assertEqual((code, out, bao.writes), (0, "", []))
        self.assertEqual(held, {"checkmk": LOGIN["platform/monitoring/checkmk"]})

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

    def finish(self, applied, fail="", end="false", signal_at=""):
        """Args:
        applied: whether the run holds apply writes no settle confirmed.
        fail: the ``monitoring.py`` command the stand-in fails, none if empty.
        end: the command the shell ends with.
        signal_at: the ``monitoring.py`` command during which the stand-in
            sends the shell a TERM, none if empty.

        Returns:
            The exit code, stderr and the steps run of a shell that defines
            ``undo_apply`` and ``finish`` of ``monitoring.sh`` and then fails.
        """
        text = read_text(str(SHELL))
        start = text.index("undo_apply() {")
        functions = text[start : text.index("\n}\n", text.index("finish() {")) + 3]
        traps = "\n".join(
            line for line in text.splitlines() if line.startswith("trap ")
        )
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "steps"
            script = (
                "set -euo pipefail\nexec 3>&1\n"
                "SCRIPT=monitoring.sh UNDO_FAILED=4 helpers=/x alias=ws-x MONITOR_HOST=target\n"
                f'workdir="{tmp}/work"\nmkdir "$workdir"\n'
                'python3() { local step="$2"; if [ "$1" = -I ]; then step="$3"; fi\n'
                '  echo "$step" >>"$RECORD"; if [ "$step" = "$SIGNAL_AT" ]; then kill -TERM $$; fi\n'
                '  [ "$step" != "$FAIL" ]; }\n'
                'push_prometheus() { echo push >>"$RECORD"; }\n'
                f"{functions}"
                f"applied={1 if applied else 0}\n"
                f"{traps}\n{end}\n"
            )
            done = subprocess.run(
                ["bash", "-c", script],
                env={
                    "PATH": os.environ["PATH"],
                    "RECORD": str(record),
                    "FAIL": fail,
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
        self.assertEqual(steps, ["plan", "secrets", "prometheus", "push", "checkmk"])

    def test_a_failure_before_the_apply_writes_takes_nothing_back(self) -> None:
        self.assertEqual(self.finish(False), (1, "", []))

    def test_a_failing_undo_exits_4_and_names_what_is_left(self) -> None:
        code, stderr, steps = self.finish(True, fail="secrets")
        self.assertEqual(code, 4)
        self.assertIn("left its token, digest and agent key behind", stderr)
        self.assertIn("run monitoring remove for target", stderr)
        self.assertEqual(
            steps, ["plan", "secrets", "prometheus", "push", "checkmk", "refuse"]
        )
        code, stderr, steps = self.finish(True, fail="checkmk")
        self.assertEqual(code, 4)
        self.assertIn("left its Checkmk host behind", stderr)
        self.assertEqual(
            steps, ["plan", "secrets", "prometheus", "push", "checkmk", "refuse"]
        )

    def test_a_second_term_during_the_undo_never_cuts_it_short(self) -> None:
        for end in ("false", "kill -TERM $$"):
            with self.subTest(end=end):
                code, _, steps = self.finish(True, end=end, signal_at="secrets")
                self.assertEqual(code, 143 if "kill" in end else 1)
                self.assertEqual(
                    steps, ["plan", "secrets", "prometheus", "push", "checkmk"]
                )

    def test_a_signal_takes_the_apply_back_and_keeps_its_exit_status(self) -> None:
        for signal, status in (("TERM", 143), ("HUP", 129), ("INT", 130)):
            with self.subTest(signal=signal):
                code, _, steps = self.finish(True, end=f"kill -{signal} $$")
                self.assertEqual(code, status)
                self.assertEqual(
                    steps, ["plan", "secrets", "prometheus", "push", "checkmk"]
                )
                self.assertEqual(
                    self.finish(False, end=f"kill -{signal} $$")[::2], (status, [])
                )

    def test_a_signal_whose_undo_leaves_writes_exits_4(self) -> None:
        for signal in ("TERM", "HUP", "INT"):
            with self.subTest(signal=signal):
                code, stderr, steps = self.finish(
                    True, fail="checkmk", end=f"kill -{signal} $$"
                )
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
