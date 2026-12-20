"""Behaviour of the swarm convergence gate.

``stack_ready.sh`` decides whether a swarm deploy is done. It is driven by an
Ansible ``until`` loop that keeps polling on rc 1 and gives up at once on rc 2,
so both its verdict and how much it prints on a failing poll matter. Exercised
here against a stub docker: a fully replicated stack passes, a short one keeps
the caller waiting, a completed one-shot counts as done, and every task row
reaches the caller.

The two terminal verdicts are split by the task's current state, because that is
what says whether docker ever ran the container. A task rejected or left
unschedulable never started, so docker has already judged the spec unrunnable
and the verdict needs no clock, unless its pull only failed to dial the
registry: a registry task rescheduled during a node flap refuses connections for
seconds, which says nothing about the spec. A task that failed did run, and a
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
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from ._stack_ready_stub import run_gate

if TYPE_CHECKING:
    import subprocess

WEB_THREE_RUNNING = (
    "demo_web|Running 2 minutes ago\n"
    "demo_web|Running 2 minutes ago\n"
    "demo_web|Running 2 minutes ago\n"
)


class TestStackReady(unittest.TestCase):
    _run = staticmethod(run_gate)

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
        self.assertIn("No such image", proc.stderr)
        self.assertIn("stuck: demo_reg", proc.stderr)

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

    def test_error_free_task_rows_are_echoed_and_keep_the_caller_waiting(self) -> None:
        proc = self._run(
            "demo_slow 0/1\n",
            "demo_slow.1 desired=Running current=Preparing error=\n",
            "demo_slow.1|Preparing 2 seconds ago|\n",
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("demo_slow.1", proc.stderr)
        self.assertIn("current=Preparing", proc.stderr)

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

    def _flapping(self, **kwargs) -> subprocess.CompletedProcess:
        return self._run(
            "demo_flap 0/1\n",
            "demo_flap.1 desired=Running current=Starting error=\n",
            "demo_flap.1|Ready 1 second ago|\n"
            "demo_flap.1|Failed 2 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 8 seconds ago|task: non-zero exit (1)\n"
            "demo_flap.1|Failed 14 seconds ago|task: non-zero exit (1)\n",
            **kwargs,
        )

    def test_a_stuck_service_prints_its_last_log_lines(self) -> None:
        proc = self._flapping(
            churning=600,
            service_logs="demo_flap.1.abc@node | ModuleNotFoundError: No module named 'git'\n",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("last 50 log lines of demo_flap:", proc.stderr)
        self.assertIn("ModuleNotFoundError: No module named 'git'", proc.stderr)

    def test_a_stuck_service_prints_its_journald_lines_when_its_tasks_log_there(
        self,
    ) -> None:
        proc = self._flapping(
            churning=600,
            task_containers="demo_flap.1.abc\n",
            journal="2026-12-14T10:00:00+0000 host web-app-demo[1]: ModuleNotFoundError\n",
            service_logs="should not appear\n",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("last 50 journald lines of demo_flap:", proc.stderr)
        self.assertIn("ModuleNotFoundError", proc.stderr)
        self.assertNotIn("should not appear", proc.stderr)

    def test_an_empty_journal_falls_back_to_docker_service_logs(self) -> None:
        proc = self._flapping(
            churning=600,
            task_containers="demo_flap.1.abc\n",
            service_logs="demo_flap.1.abc@node | from docker\n",
        )
        self.assertIn("last 50 log lines of demo_flap:", proc.stderr)
        self.assertIn("from docker", proc.stderr)

    def test_a_service_still_in_its_grace_window_prints_no_logs(self) -> None:
        proc = self._flapping(churning=0, service_logs="should not appear\n")
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("should not appear", proc.stderr)

    def test_unreadable_logs_are_reported_without_changing_the_verdict(self) -> None:
        proc = self._flapping(churning=600, service_logs_fails=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn(
            "demo_flap: docker service logs failed: logs unavailable", proc.stderr
        )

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

    def test_a_missing_task_state_dump_is_not_echoed_as_a_blank_line(self) -> None:
        proc = self._run(
            "demo_slow 0/1\n",
            "demo_slow.1 desired=Running current=Preparing error=\n",
        )
        self.assertNotIn("\n    \n", proc.stderr)


if __name__ == "__main__":
    unittest.main()
