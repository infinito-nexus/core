"""Behaviour of the swarm convergence gate.

``stack_ready.sh`` decides whether a swarm deploy is done. It is driven by an
Ansible ``until`` loop that keeps polling on rc 1 and gives up at once on rc 2,
so its verdict matters. Exercised here against a stub docker: a fully replicated
stack passes, a short one keeps the caller waiting and a completed one-shot
counts as done.

The two terminal verdicts are split by the task's current state, because that is
what says whether docker ever ran the container. A task rejected or left
unschedulable never started, so docker has already judged the spec unrunnable
and the verdict needs no clock, unless a node flap explains the error, which
says nothing about the spec: a registry task that was rescheduled refuses
connections for seconds, and a task no node takes while one is down is placed as
soon as that node is back. A task that failed did run, and a
crash loop waiting out a dependency is indistinguishable from one that never
converges, so only the grace-gated strike counter may end it - never on the
newest row alone, and never on errors left below a finished attempt. That
counter is armed off the service's own ``UpdatedAt``, so an unreadable epoch has
to keep the caller waiting rather than arm it.

A service whose ``UpdateStatus`` latched or rolled back is terminal on its own,
without any task row: swarm will not leave that state until the next stack
deploy, and a revert leaves the replica count full for the previous spec. A
service still ``updating`` keeps the caller waiting instead, and so does a
service whose desired replicas are only met by old-spec tasks that have not been
replaced yet - docker's own replica column counts those as running, so the gate
counts the tasks carrying desired-state=running rather than reading that column.
A slot that runs again keeps the caller waiting as well: a crash loop is judged
while it is down.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

GATE = (
    PROJECT_ROOT
    / "roles"
    / "sys-svc-compose"
    / "files"
    / "shell"
    / "swarm"
    / "stack_ready.sh"
)
HELPERS = Path(__file__).parent / "fixtures" / "stack_ready"
WEB_THREE_RUNNING = (
    "demo_web|Running 2 minutes ago\n"
    "demo_web|Running 2 minutes ago\n"
    "demo_web|Running 2 minutes ago\n"
)


def _named(proc: subprocess.CompletedProcess) -> list[str]:
    return re.findall(r"label=com\.docker\.swarm\.service\.name=(\S+)", proc.stderr)


def _stub_bin(tmp: str) -> Path:
    stub_bin = Path(tmp) / "bin"
    stub_bin.mkdir()
    for tool in ("docker", "timeout"):
        (stub_bin / tool).symlink_to(HELPERS / f"{tool}.sh")
    return stub_bin


class TestStackReady(unittest.TestCase):
    def _run(
        self,
        services: str,
        service_ps: str = "",
        service_errors: str | None = "",
        service_inspect: str = "",
        service_running: str = "",
        churning: int = 0,
        updated_at: str | None = None,
        deploy_since: str = "",
        deployed_services: str = "",
        inspect_startedat_fails: bool = False,
        service_inspect_plain: str = "",
    ) -> subprocess.CompletedProcess:
        """Poll the gate once, ``churning`` seconds into a non-converged deploy.

        Args:
            services: ``docker stack services`` table the stub returns.
            service_ps: verbose ``docker service ps`` table for the report.
            service_errors: ``name|current state|error`` rows, newest first; None fails.
            service_inspect: ``name update-state`` rows for the latched check.
            service_running: ``service|current state`` rows carrying
                desired-state=running, one per task of the current spec.
            churning: seconds since the deploy bumped the service ``UpdatedAt``.
            updated_at: raw ``UpdatedAt`` epoch, overriding ``churning``.
            deploy_since: epoch seconds the deploy stamped before it ran.
            deployed_services: space-separated services the deploy reported
                creating or updating.
            inspect_startedat_fails: reject the StartedAt format, as an older
                docker would.
            service_inspect_plain: rows the fallback format returns.
        """
        if updated_at is None:
            updated_at = str(int(time.time()) - churning)
        with tempfile.TemporaryDirectory() as tmp:
            stub_bin = _stub_bin(tmp)
            env = dict(os.environ)
            env.update(
                STACK="demo",
                FATAL_GRACE="180",
                STEADY_SECONDS="10",
                STACK_SERVICES=services,
                SERVICE_PS=service_ps,
                SERVICE_ERRORS=service_errors or "",
                ERRORS_UNREADABLE="1" if service_errors is None else "",
                SERVICE_INSPECT=service_inspect,
                SERVICE_RUNNING=service_running,
                SERVICE_UPDATED_AT=updated_at,
                DEPLOY_SINCE=deploy_since,
                DEPLOYED_SERVICES=deployed_services,
                INSPECT_STARTEDAT_FAILS="1" if inspect_startedat_fails else "",
                SERVICE_INSPECT_PLAIN=service_inspect_plain,
                PATH=f"{stub_bin}:{env['PATH']}",
                BASH_ENV="",
            )
            return subprocess.run(
                ["bash", str(GATE)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_a_service_with_no_update_in_flight_converges(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web none\n",
            service_running=WEB_THREE_RUNNING,
        )
        self.assertEqual(proc.returncode, 0)

    def test_an_update_in_flight_keeps_the_caller_waiting(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_ps="demo_web.1 desired=Running current=Starting error=\n",
            service_inspect="demo_web updating\n",
            service_running=WEB_THREE_RUNNING,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("demo_web(updating)", proc.stderr)
        self.assertIn("rolling update still in flight", proc.stderr)
        self.assertEqual(_named(proc), ["demo_web"])

    def test_the_previous_rounds_completed_update_does_not_count_as_converged(
        self,
    ) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web completed 1788397200\n",
            service_running=WEB_THREE_RUNNING,
            deploy_since="1788398643",
            deployed_services="demo_web",
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("demo_web(pending)", proc.stderr)

    def test_a_service_the_deploy_left_alone_converges_on_its_old_update(
        self,
    ) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web completed 1788397200\n",
            service_running=WEB_THREE_RUNNING,
            deploy_since="1788398643",
            deployed_services="demo_other",
        )
        self.assertEqual(proc.returncode, 0)

    def test_an_update_registered_after_the_deploy_converges(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web completed 1788398649\n",
            service_running=WEB_THREE_RUNNING,
            deploy_since="1788398643",
            deployed_services="demo_web",
        )
        self.assertEqual(proc.returncode, 0)

    def test_a_stamp_that_is_not_epoch_seconds_disables_the_check(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web completed 2026-09-03 01:00:00 +0000 UTC\n",
            service_running=WEB_THREE_RUNNING,
            deploy_since="2026-09-03T01:24:03Z",
            deployed_services="demo_web",
        )
        self.assertEqual(proc.returncode, 0)

    def test_a_docker_that_rejects_the_stamp_format_falls_back_instead_of_stalling(
        self,
    ) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_running=WEB_THREE_RUNNING,
            deploy_since="1788398643",
            deployed_services="demo_web",
            inspect_startedat_fails=True,
            service_inspect_plain="demo_web completed -\n",
        )
        self.assertEqual(proc.returncode, 0)

    def test_a_service_without_a_recorded_update_start_is_left_alone(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web completed -\n",
            service_running=WEB_THREE_RUNNING,
            deploy_since="1788398643",
            deployed_services="demo_web",
        )
        self.assertEqual(proc.returncode, 0)

    def test_without_a_deploy_stamp_the_gate_keeps_its_old_behaviour(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_inspect="demo_web completed 1788397200\n",
            service_running=WEB_THREE_RUNNING,
        )
        self.assertEqual(proc.returncode, 0)

    def test_old_spec_tasks_left_running_do_not_fill_the_replica_count(self) -> None:
        """Docker's replica column counts every Running task, draining old-spec
        ones included, so a stack mid-rollout reads as full."""
        proc = self._run(
            "demo_web 3/3\n",
            service_ps="demo_web.1 desired=Running current=Preparing error=\n",
            service_inspect="demo_web completed\n",
            service_running=(
                "demo_web|Running 2 minutes ago\ndemo_web|Running 2 minutes ago\n"
            ),
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not converged", proc.stderr)
        self.assertIn("demo_web", proc.stderr)

    def test_a_latched_update_gives_up_instead_of_polling(self) -> None:
        for latched in ("paused", "rollback_paused"):
            with self.subTest(state=latched):
                proc = self._run(
                    "demo_web 3/3\n",
                    service_ps="demo_web.1 desired=Shutdown current=Failed error=oom\n",
                    service_inspect=f"demo_web {latched}\n",
                )
                self.assertEqual(proc.returncode, 2)
                self.assertIn(f"demo_web({latched})", proc.stderr)
                self.assertIn("without another stack deploy", proc.stderr)
                self.assertEqual(_named(proc), ["demo_web"])

    def test_a_rolled_back_update_fails_even_though_replicas_are_full(self) -> None:
        """A revert leaves N/N of the PREVIOUS spec, so the replica check alone
        would report this stack as converged."""
        for reverted in ("rollback_started", "rollback_completed"):
            with self.subTest(state=reverted):
                proc = self._run(
                    "demo_web 3/3\n", service_inspect=f"demo_web {reverted}\n"
                )
                self.assertEqual(proc.returncode, 2)
                self.assertIn(f"demo_web({reverted})", proc.stderr)

    def test_a_fully_replicated_stack_converges(self) -> None:
        proc = self._run(
            "demo_web 3/3\ndemo_db 1/1\n",
            service_running=WEB_THREE_RUNNING + "demo_db|Running 4 minutes ago\n",
        )
        self.assertEqual(proc.returncode, 0)

    def _full(self, age: str, failures: int, **options) -> subprocess.CompletedProcess:
        """
        Args:
            age: how long the running task is up, as docker words it.
            failures: attempts of the same slot that failed before it.
            options: passed on to ``_run``.
        """
        failed = "demo_flap.1|Failed 9 seconds ago|task: non-zero exit (3)\n"
        return self._run(
            "demo_flap 1/1\n",
            service_errors=f"demo_flap.1|Running {age} ago|\n" + failed * failures,
            service_running=f"demo_flap|Running {age} ago\n",
            **options,
        )

    def test_a_crash_loop_does_not_converge_while_it_happens_to_run(self) -> None:
        for age in ("less than a second", "1 second", "9 seconds"):
            with self.subTest(age=age):
                proc = self._full(age, failures=1)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(_named(proc), ["demo_flap"])

    def test_a_replacement_that_stays_up_converges(self) -> None:
        for age in ("10 seconds", "about a minute", "3 minutes"):
            with self.subTest(age=age):
                self.assertEqual(self._full(age, failures=4).returncode, 0)

    def test_a_first_task_converges_as_soon_as_it_runs(self) -> None:
        self.assertEqual(self._full("less than a second", failures=0).returncode, 0)

    def test_a_service_that_just_recovered_waits_even_past_the_grace(self) -> None:
        proc = self._full("2 seconds", failures=3, churning=600)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("stuck:", proc.stderr)
        self.assertEqual(_named(proc), ["demo_flap"])

    def test_a_slot_that_recovers_between_two_reads_waits(self) -> None:
        proc = self._run(
            "demo_flap 0/1\n",
            service_errors="demo_flap.1|Running 1 second ago|\n"
            + "demo_flap.1|Failed 9 seconds ago|task: non-zero exit (3)\n" * 3,
            churning=600,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("stuck:", proc.stderr)

    def test_a_recovering_service_does_not_hide_one_that_is_stuck(self) -> None:
        failed = "Failed 9 seconds ago|task: non-zero exit (3)\n"
        proc = self._run(
            "demo_flap 1/1\ndemo_down 0/1\n",
            service_errors=(
                "demo_flap.1|Running 2 seconds ago|\n"
                + f"demo_flap.1|{failed}" * 3
                + "demo_down.1|Ready 1 second ago|\n"
                + f"demo_down.1|{failed}" * 3
            ),
            service_running="demo_flap|Running 2 seconds ago\n",
            churning=600,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("stuck: demo_down", proc.stderr)
        self.assertNotIn("stuck: demo_flap", proc.stderr)
        self.assertCountEqual(_named(proc), ["demo_flap", "demo_down"])

    def test_unreadable_attempts_keep_the_caller_waiting(self) -> None:
        proc = self._run(
            "demo_web 3/3\n",
            service_errors=None,
            service_running=WEB_THREE_RUNNING,
        )
        self.assertEqual(proc.returncode, 1)

    def test_a_short_service_does_not_converge(self) -> None:
        proc = self._run("demo_web 2/3\n")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not converged", proc.stderr)
        self.assertIn("demo_web", proc.stderr)

    def test_a_completed_oneshot_counts_as_converged(self) -> None:
        proc = self._run(
            "demo_init 0/1\n",
            "demo_init.1|Shutdown|Complete 3 minutes ago\n",
        )
        self.assertEqual(proc.returncode, 0)

    def test_a_rejected_task_is_terminal_without_any_grace(self) -> None:
        proc = self._run(
            "demo_reg 0/1\n",
            "demo_reg.1 desired=Ready current=Rejected error=No such image: reg/nope\n",
            "demo_reg.1|Rejected 3 seconds ago|No such image: reg/nope\n",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("No such image", proc.stdout + proc.stderr)
        self.assertIn("stuck: demo_reg", proc.stderr)
        self.assertEqual(_named(proc), ["demo_reg"])

    def test_a_rejection_that_never_reached_the_registry_waits_for_the_grace(
        self,
    ) -> None:
        refused = (
            'Get "http://mgr-01:5000/v2/": dial tcp 192.168.244.10:5000: '
            "connect: connection refused"
        )
        rows = (
            f"demo_proxy.3|Rejected less than a second ago|{refused}\n"
            f"demo_proxy.3|Rejected 4 seconds ago|{refused}\n"
            f"demo_proxy.3|Rejected 7 seconds ago|{refused}\n"
        )
        waiting = self._run(
            "demo_proxy 2/3\n",
            f"demo_proxy.3 desired=Ready current=Rejected error={refused}\n",
            rows,
            churning=90,
        )
        self.assertEqual(waiting.returncode, 1)
        self.assertNotIn("stuck:", waiting.stderr)
        past_grace = self._run(
            "demo_proxy 2/3\n",
            f"demo_proxy.3 desired=Ready current=Rejected error={refused}\n",
            rows,
            churning=600,
        )
        self.assertEqual(past_grace.returncode, 2)
        self.assertIn("stuck: demo_proxy", past_grace.stderr)

    def test_a_task_no_node_takes_while_one_is_down_waits_for_the_grace(self) -> None:
        down = (
            "no suitable node (scheduling constraints not satisfied on 2 nodes; "
            "1 node not available for new tasks)"
        )
        for churning, verdict in ((90, 1), (600, 2)):
            with self.subTest(churning=churning):
                proc = self._run(
                    "demo_runner 0/1\n",
                    f"demo_runner.1 desired=Ready current=Pending error={down}\n",
                    f"demo_runner.1|Pending less than a second ago|{down}\n",
                    churning=churning,
                )
                self.assertEqual(proc.returncode, verdict)
                self.assertEqual("stuck: demo_runner" in proc.stderr, verdict == 2)

    def test_an_unschedulable_task_is_terminal_without_any_grace(self) -> None:
        proc = self._run(
            "demo_place 0/1\n",
            "demo_place.1 desired=Running current=Pending error=no suitable node\n",
            "demo_place.1|Pending 28 seconds ago|no suitable node\n",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("stuck: demo_place", proc.stderr)

    def test_a_newest_failed_attempt_alone_is_never_terminal(self) -> None:
        """A container that ran and died may still be waiting out a dependency."""
        proc = self._run(
            "demo_boot 0/1\n",
            "demo_boot.1 desired=Shutdown current=Failed error=task: non-zero exit (1)\n",
            "demo_boot.1|Failed 1 second ago|task: non-zero exit (1)\n",
        )
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("stuck:", proc.stderr)

    def test_every_service_that_is_not_running_is_named(self) -> None:
        proc = self._run(
            "demo_slow 0/1\ndemo_web 3/3\ndemo_late 0/1\n",
            "demo_slow.1 desired=Running current=Preparing error=\n",
            "demo_slow.1|Preparing 2 seconds ago|\n",
            service_running=WEB_THREE_RUNNING,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(_named(proc), ["demo_slow", "demo_late"])

    def test_a_fresh_attempt_after_two_failures_still_waits(self) -> None:
        proc = self._run(
            "demo_boot 0/1\n",
            "demo_boot.1 desired=Running current=Starting error=\n",
            "demo_boot.1|Ready 1 second ago|\n"
            "demo_boot.1|Failed 2 seconds ago|task: non-zero exit (1)\n"
            "demo_boot.1|Failed 8 seconds ago|task: non-zero exit (1)\n",
            churning=600,
        )
        self.assertEqual(proc.returncode, 1)

    def test_a_slot_that_burned_three_attempts_is_terminal(self) -> None:
        proc = self._run(
            "demo_flap 0/1\n",
            "demo_flap.1 desired=Running current=Starting error=\n",
            "demo_flap.1|Ready 1 second ago|\n"
            "demo_flap.1|Failed 2 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 8 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 14 seconds ago|task: non-zero exit (1)\n",
            churning=600,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("stuck: demo_flap", proc.stderr)

    def test_three_attempts_inside_the_grace_window_still_wait(self) -> None:
        proc = self._run(
            "demo_flap 0/1\n",
            "demo_flap.1 desired=Running current=Starting error=\n",
            "demo_flap.1|Ready 1 second ago|\n"
            "demo_flap.1|Failed 2 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 8 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 14 seconds ago|task: non-zero exit (1)\n",
        )
        self.assertEqual(proc.returncode, 1)

    def test_errors_below_a_finished_attempt_do_not_carry_over(self) -> None:
        proc = self._run(
            "demo_again 0/1\n",
            "demo_again.1 desired=Running current=Pending error=\n",
            "demo_again.1|Pending 1 second ago|\n"
            "demo_again.1|Shutdown 4 seconds ago|\n"
            "demo_again.1|Failed 9 seconds ago|task: non-zero exit (1)\n"
            "demo_again.1|Failed 15 seconds ago|task: non-zero exit (1)\n"
            "demo_again.1|Failed 21 seconds ago|task: non-zero exit (1)\n",
            churning=600,
        )
        self.assertEqual(proc.returncode, 1)

    def test_an_unreadable_deploy_epoch_keeps_the_caller_waiting(self) -> None:
        proc = self._run(
            "demo_flap 0/1\n",
            "demo_flap.1 desired=Running current=Starting error=\n",
            "demo_flap.1|Ready 1 second ago|\n"
            "demo_flap.1|Failed 2 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 8 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 14 seconds ago|task: non-zero exit (1)\n",
            updated_at="<no value>",
        )
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
