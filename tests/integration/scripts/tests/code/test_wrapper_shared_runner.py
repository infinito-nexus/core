"""The test, lint and lint-install wrappers run in the shared test runner infinito-test-<hash>."""

from __future__ import annotations

import os
import re
import subprocess
import unittest

from tests.integration.scripts.tests.code._wrapper_runner import (
    RUN_SCRIPT,
    RUNNER_CHANGES,
    STATUS_SCRIPT,
    WrapperRunner,
    runner_in,
)


class TestWrapperSharedRunner(WrapperRunner, unittest.TestCase):
    def test_the_test_run_execs_in_the_runner_with_the_checkout_as_workdir(
        self,
    ) -> None:
        done, calls = self._test_run(self.primary)
        self.assertEqual(done.returncode, 0, done.stderr)
        call = self._runner_exec(calls)
        self.assertIn(f"--workdir {self.primary} ", call)
        self.assertIn(f"-e INFINITO_SRC_DIR={self.primary} ", call)
        self.assertIn(f"-e TMPDIR={self._tmpdir(self.primary)} ", call)
        self.assertIn(f"-e BASH_ENV={self.primary}/scripts/meta/env/load.sh ", call)
        self.assertRegex(
            call, r" infinito-test-[0-9a-f]{16} taskset -c \S+ bash --login "
        )
        self.assertTrue(
            call.endswith(f"bash --login {self.primary}/{RUN_SCRIPT}"), call
        )

    def test_the_runner_exec_keeps_the_callers_cpu_pin_and_worker_sizing(
        self,
    ) -> None:
        pinned = frozenset({0})
        sizing = {
            "INFINITO_WORKER_CPU": "1",
            "OMP_NUM_THREADS": "2",
            "OPENBLAS_NUM_THREADS": "3",
        }
        done, calls = self._test_run(self.primary, cpus=pinned, **sizing)
        self.assertEqual(done.returncode, 0, done.stderr)
        call = self._runner_exec(calls)
        for name, value in sizing.items():
            self.assertIn(f"-e {name}={value} ", call)
        self.assertRegex(call, r" infinito-test-[0-9a-f]{16} taskset -c 0 bash ")

    def _git_exit_as_another_owner(self, config: dict[str, str]) -> int:
        """
        Args:
            config: the ``GIT_CONFIG_*`` entries git runs with.

        Returns:
            The exit status of a git call in a checkout git takes for foreign.
        """
        return subprocess.run(
            ["git", "ls-files"],
            cwd=self.primary,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.home),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1",
                **config,
            },
            capture_output=True,
            check=False,
        ).returncode

    def test_git_in_the_runner_trusts_a_checkout_of_another_owner(self) -> None:
        _, calls = self._test_run(self.primary)
        config = dict(
            re.findall(
                r"-e (GIT_CONFIG_\w+)=(.+?)(?= -e | infinito-test-)",
                self._runner_exec(calls),
            )
        )
        self.assertNotEqual(self._git_exit_as_another_owner({}), 0)
        self.assertEqual(self._git_exit_as_another_owner(config), 0)

    def test_the_test_run_never_starts_a_deploy_stack(self) -> None:
        _, calls = self._test_run(self.primary)
        self.assertFalse([call for call in calls if call.startswith("make ")], calls)
        self.assertFalse(
            [call for call in calls if call.startswith("docker compose")], calls
        )

    def test_the_runner_mounts_the_primary_checkout_and_the_worktree_root(self) -> None:
        _, calls = self._test_run(self.primary)
        run = next(call for call in calls if call.startswith("docker run "))
        self.assertIn(f"-v {self.primary}:{self.primary} ", run)
        self.assertIn(f"-v {self.worktrees}:{self.worktrees} ", run)
        self.assertIn(
            f"nexus.infinito.worktree-roots={self.primary}:{self.worktrees} ", run
        )
        self.assertIn(" --privileged ", run)
        self.assertTrue(
            [
                call
                for call in calls
                if call.startswith("docker exec ")
                and " timeout 600 systemctl is-system-running --wait" in call
            ],
            calls,
        )

    def test_the_runner_joins_the_infra_network_attach_names(self) -> None:
        _done, calls = self._test_run(self.primary, STUB_INFRA_NETWORK="infinito-infra")
        run = next(call for call in calls if call.startswith("docker run "))
        self.assertIn("--network infinito-infra", run)
        self.assertIn("python -m cli.administration.infra attach", calls)

    def test_without_an_attached_network_the_runner_joins_none(self) -> None:
        _done, calls = self._test_run(self.primary, STUB_INFRA_NETWORK="")
        run = next(call for call in calls if call.startswith("docker run "))
        self.assertNotIn("--network", run)

    def test_the_worktree_roots_override_replaces_the_default_mounts(self) -> None:
        roots = f"{self.primary}:{self.outside}"
        _, calls = self._test_run(self.outside, INFINITO_WORKTREE_ROOTS=roots)
        run = next(call for call in calls if call.startswith("docker run "))
        self.assertIn(f"-v {self.outside}:{self.outside} ", run)
        self.assertNotIn(str(self.worktrees), run)
        self.assertIn(f"--workdir {self.outside} ", self._runner_exec(calls))

    def test_two_checkouts_share_the_runner_with_their_own_workdir_and_tmpdir(
        self,
    ) -> None:
        _, primary_calls = self._test_run(self.primary)
        _, linked_calls = self._test_run(self.linked)
        primary_exec = self._runner_exec(primary_calls)
        linked_exec = self._runner_exec(linked_calls)
        self.assertEqual(runner_in(primary_exec), runner_in(linked_exec))
        self.assertIn(f"--workdir {self.linked} ", linked_exec)
        self.assertIn(f"-e TMPDIR={self._tmpdir(self.linked)} ", linked_exec)
        self.assertNotEqual(self._tmpdir(self.linked), self._tmpdir(self.primary))

    def test_a_missing_image_is_built_for_the_image_source_dir(self) -> None:
        done, calls = self._test_run(self.linked, STUB_IMAGE_MISSING="1")
        self.assertEqual(done.returncode, 0, done.stderr)
        build = next(call for call in calls if call.startswith("docker build "))
        self.assertIn("--build-arg INFINITO_SRC_DIR=/opt/src/infinito ", build)
        self.assertIn("--target toolchain", build)
        self.assertLess(
            calls.index(build),
            calls.index(next(c for c in calls if c.startswith("docker run "))),
        )

    def test_a_running_runner_is_reused(self) -> None:
        _, calls = self._test_run(
            self.linked,
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=f"{self.primary}:{self.worktrees}",
        )
        self.assertFalse([call for call in calls if call.startswith("docker run ")])
        self.assertIn(f"--workdir {self.linked} ", self._runner_exec(calls))

    def test_a_stopped_runner_boots_before_its_tmpdir_is_made(self) -> None:
        done, calls = self._test_run(
            self.linked,
            STUB_RUNNER_STATE="false",
            STUB_RUNNER_ROOTS=f"{self.primary}:{self.worktrees}",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        start = next(call for call in calls if call.startswith("docker start "))
        booted = next(
            call
            for call in calls
            if " timeout 600 systemctl is-system-running --wait" in call
        )
        mkdir = next(
            call
            for call in calls
            if call.endswith(f" mkdir -p {self._tmpdir(self.linked)}")
        )
        self.assertLess(calls.index(start), calls.index(booted))
        self.assertLess(calls.index(booted), calls.index(mkdir))

    def _boot_probes_before_mkdir(self, calls: list[str]) -> list[str]:
        mkdir = next(
            index
            for index, call in enumerate(calls)
            if call.endswith(f" mkdir -p {self._tmpdir(self.linked)}")
        )
        return [
            call
            for call in calls[:mkdir]
            if " systemctl is-system-running --wait" in call
        ]

    def test_a_new_runner_polls_systemd_until_it_answers_before_its_tmpdir_is_made(
        self,
    ) -> None:
        done, calls = self._test_run(self.linked, STUB_SYSTEM_STATES="offline,,running")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self._boot_probes_before_mkdir(calls)), 3, calls)

    def test_a_runner_systemd_answered_for_is_probed_once(self) -> None:
        done, calls = self._test_run(self.linked, STUB_SYSTEM_STATES="degraded")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self._boot_probes_before_mkdir(calls)), 1, calls)

    def test_a_runner_systemd_never_answers_for_stops_polling_at_the_timeout(
        self,
    ) -> None:
        done, calls = self._test_run(
            self.linked,
            STUB_SYSTEM_STATES="offline",
            INFINITO_WAIT_HEALTH_TIMEOUT_S="1",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(len(self._boot_probes_before_mkdir(calls)), (1, 2, 3), calls)

    def test_a_checkout_outside_the_roots_is_refused(self) -> None:
        done, calls = self._test_run(self.outside)
        self.assertEqual(done.returncode, 2)
        self.assertIn(str(self.outside), done.stderr)
        self.assertIn(str(self.primary), done.stderr)
        self.assertIn(str(self.worktrees), done.stderr)
        self.assertIn("make test-runner-down", done.stderr)
        self.assertFalse(
            [call for call in calls if call.startswith(("docker run", "docker exec"))]
        )

    def test_a_running_runner_refuses_a_checkout_outside_its_mounts(self) -> None:
        done, calls = self._test_run(
            self.linked,
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=str(self.primary),
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn(f"({self.primary})", done.stderr)
        self.assertFalse([call for call in calls if call.startswith("docker exec")])

    def test_a_runner_started_from_a_shared_clone_mounts_the_lending_checkout(
        self,
    ) -> None:
        done, calls = self._test_run(self.clone)
        self.assertEqual(done.returncode, 0, done.stderr)
        run = next(call for call in calls if call.startswith("docker run "))
        self.assertIn(f"-v {self.primary}:{self.primary} ", run)
        self.assertIn(
            f"nexus.infinito.worktree-roots={self.clone}:{self.worktrees}:{self.primary} ",
            run,
        )

    def test_a_runner_started_from_a_shared_clone_takes_a_linked_worktree(
        self,
    ) -> None:
        _, calls = self._test_run(
            self.linked,
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=f"{self.clone}:{self.worktrees}:{self.primary}",
        )
        self.assertIn(f"--workdir {self.linked} ", self._runner_exec(calls))

    def test_a_runner_started_from_a_shared_clone_refuses_a_linked_worktree(
        self,
    ) -> None:
        done, calls = self._test_run(
            self.linked,
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=f"{self.clone}:{self.worktrees}:{self.objects}",
        )
        self.assertEqual(done.returncode, 2, done.stderr)
        git_dir = self.primary / ".git"
        self.assertIn(
            f"needs {git_dir} {git_dir}/worktrees/{self.linked.name} outside",
            done.stderr,
        )
        self.assertIn("make test-runner-down", done.stderr)
        self.assertFalse([call for call in calls if call.startswith("docker exec")])

    def test_a_running_runner_refuses_a_shared_clone_without_its_alternates(
        self,
    ) -> None:
        done, calls = self._test_run(
            self.clone, STUB_RUNNER_STATE="true", STUB_RUNNER_ROOTS=str(self.worktrees)
        )
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn(f"needs {self.objects} outside", done.stderr)
        self.assertFalse([call for call in calls if call.startswith("docker exec")])

    def test_a_shared_clone_reuses_a_runner_mounting_its_alternates(self) -> None:
        _, calls = self._test_run(
            self.clone,
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=f"{self.primary}:{self.worktrees}",
        )
        self.assertIn(f"--workdir {self.clone} ", self._runner_exec(calls))

    def test_the_lint_wrapper_execs_in_the_same_runner(self) -> None:
        _, test_calls = self._test_run(self.linked)
        done, calls = self._run(self.linked, "scripts/lint/wrapper.sh", "python")
        self.assertEqual(done.returncode, 0, done.stderr)
        call = self._runner_exec(calls)
        self.assertEqual(runner_in(self._runner_exec(test_calls)), runner_in(call))
        self.assertTrue(
            call.endswith(f" bash {self.linked}/scripts/lint/python.sh"), call
        )
        self.assertIn(f"--workdir {self.linked} ", call)
        self.assertIn("-e LINT_DIFF_FILES= ", call)

    def test_the_lint_install_wrapper_execs_in_the_same_runner(self) -> None:
        done, calls = self._run(self.primary, "scripts/install/wrapper.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        call = self._runner_exec(calls)
        self.assertRegex(
            call,
            r" infinito-test-[0-9a-f]{16} taskset -c \S+ python3 -m utils\.install\.lint$",
        )
        self.assertFalse([call for call in calls if call.startswith("make ")])

    def test_runner_down_removes_the_runner_of_the_checkouts_image(self) -> None:
        name = self._runner_name()
        done, calls = self._run(
            self.linked, "scripts/tests/runner/down.sh", STUB_RUNNER_STATE="true"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"docker rm -f -v {name}", calls)

    def _runner_name(self) -> str:
        _, test_calls = self._test_run(self.linked)
        return runner_in(self._runner_exec(test_calls))

    def test_runner_status_shows_the_runner_of_the_checkouts_image(self) -> None:
        name = self._runner_name()
        done, calls = self._run(
            self.linked,
            STATUS_SCRIPT,
            STUB_RUNNER_STATE="true",
            STUB_RUNNER_ROOTS=f"{self.primary}:{self.worktrees}",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"Shared test runner {name} from ", done.stdout)
        self.assertIn("running=true", done.stdout)
        self.assertIn(f"worktree roots {self.primary}:{self.worktrees}", done.stdout)
        self.assertFalse([call for call in calls if call.startswith(RUNNER_CHANGES)])

    def test_runner_status_without_a_runner_starts_none(self) -> None:
        name = self._runner_name()
        done, calls = self._run(self.linked, STATUS_SCRIPT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"No shared test runner {name} exists", done.stdout)
        self.assertNotIn("running=", done.stdout)
        self.assertFalse([call for call in calls if call.startswith(RUNNER_CHANGES)])

    def test_a_named_stack_runs_the_tests_in_its_own_container(self) -> None:
        done, calls = self._test_run(
            self.primary,
            INFINITO_STACK_NAME="probe",
            INFINITO_ENV_LOADED_STACK="probe",
            STUB_COMPOSE_PS="abc123",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        execs = [call for call in calls if " exec -T " in call]
        self.assertEqual(len(execs), 1, calls)
        self.assertTrue(
            execs[0].startswith("docker compose -p probe -f compose.yml exec -T ")
        )
        self.assertRegex(
            execs[0],
            r"--workdir /opt/src/infinito infinito taskset -c \S+ bash --login ",
        )
        self.assertFalse([call for call in calls if "infinito-test-" in call])

    def test_a_named_stack_runs_the_lints_in_its_own_container(self) -> None:
        done, calls = self._run(
            self.primary,
            "scripts/lint/wrapper.sh",
            "python",
            INFINITO_STACK_NAME="probe",
            INFINITO_ENV_LOADED_STACK="probe",
            STUB_COMPOSE_PS="abc123",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        execs = [call for call in calls if " exec -T " in call]
        self.assertEqual(len(execs), 1, calls)
        self.assertTrue(
            execs[0].startswith("docker compose -p probe -f compose.yml exec -T ")
        )
        self.assertFalse([call for call in calls if "infinito-test-" in call])


if __name__ == "__main__":
    unittest.main()
