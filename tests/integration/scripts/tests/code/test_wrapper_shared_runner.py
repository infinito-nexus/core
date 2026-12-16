"""The test, lint and lint-install wrappers run in the shared test runner infinito-test-<hash>."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.integration.scripts.image._checkout import (
    git,
    loaded_env,
    loaded_in,
    toolchain_checkout,
)

EXTRA = (
    "scripts/lint/diff/files.sh",
    "scripts/lint/python.sh",
    "scripts/lint/wrapper.sh",
    "scripts/meta/compose.sh",
    "scripts/meta/env/container_cpu.sh",
    "scripts/tests/code/wrapper.sh",
    "scripts/tests/ledger/lib.sh",
    "scripts/tests/runner/down.sh",
    "scripts/tests/runner/lib.sh",
    "scripts/tests/runner/status.sh",
)
STATUS_SCRIPT = "scripts/tests/runner/status.sh"
RUNNER_CHANGES = ("docker run ", "docker start ", "docker rm ")
RUN_SCRIPT = "scripts/tests/code/run.sh"
STACK_FLAGS_MODULE = "cli.administration.deploy.development.stack"

FIXTURES = Path(__file__).parent / "fixtures"
DOCKER_STUB = FIXTURES / "wrapper" / "docker.sh"
MAKE_STUB = FIXTURES / "wrapper" / "make.sh"
PYTHON_SHIM = FIXTURES / "wrapper" / "python.sh"


def _runner_in(call: str) -> str:
    found = re.search(r"\binfinito-test-[0-9a-f]{16}\b", call)
    if not found:
        raise AssertionError(f"no runner name in {call}")
    return found.group(0)


def _executable(path: Path, fixture: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(fixture)


class TestWrapperSharedRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls._tmp.name)
        _executable(cls.base / "bin" / "docker", DOCKER_STUB)
        _executable(cls.base / "bin" / "make", MAKE_STUB)
        _executable(cls.base / "venv" / "bin" / "python", PYTHON_SHIM)
        cls.home = cls.base / "home"
        cls.worktrees = cls.home / ".local" / "share" / "worktrees"
        cls.worktrees.mkdir(parents=True)
        cls.primary = toolchain_checkout(cls.base, EXTRA)
        cls.linked = cls.worktrees / "feature"
        git(cls.primary, "worktree", "add", "--quiet", "--detach", str(cls.linked))
        cls.outside = cls.base / "elsewhere"
        git(cls.primary, "worktree", "add", "--quiet", "--detach", str(cls.outside))
        cls.clone = cls.worktrees / "clone"
        git(cls.base, "clone", "--quiet", "--shared", str(cls.primary), str(cls.clone))
        cls.objects = cls.primary / ".git" / "objects"

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _run(
        self,
        checkout: Path,
        script: str,
        *args: str,
        cpus: frozenset[int] = frozenset(),
        **overrides: str,
    ) -> tuple[subprocess.CompletedProcess, list[str]]:
        """Args:
        checkout: the checkout whose wrapper runs.
        script: the wrapper, relative to the checkout.
        args: the wrapper's arguments.
        cpus: the CPUs the wrapper is pinned to; empty leaves its affinity.
        overrides: environment entries over the loaded env.

        Returns:
            The finished wrapper and the docker and make calls the stubs logged.
        """
        env = loaded_env(
            self.base,
            HOME=str(self.home),
            MAKE=str(self.base / "bin" / "make"),
            INFINITO_VENV_DIR=str(self.base / "venv"),
            INFINITO_DOCKER_MOUNT="/var/lib/docker",
            INFINITO_WAIT_HEALTH_TIMEOUT_S="600",
            INFINITO_TEST_LEDGER="false",
            INFINITO_TEST_PATTERN="test*.py",
            INFINITO_TEST_RUNNER="docker",
            INFINITO_TEST_TYPE="unit",
            INFINITO_LINT_RUNNER="docker",
            STUB_PYTHON=sys.executable,
            STUB_STACK_FLAGS_MODULE=STACK_FLAGS_MODULE,
        )
        env.update(overrides)
        log = Path(env["STUB_LOG"])
        log.unlink(missing_ok=True)
        done = subprocess.run(
            ["bash", str(checkout / script), *args],
            cwd=checkout,
            env=loaded_in(checkout, env),
            capture_output=True,
            text=True,
            check=False,
            preexec_fn=(lambda: os.sched_setaffinity(0, cpus)) if cpus else None,
        )
        if not log.exists():
            return done, []
        return done, log.read_text().splitlines()  # nocheck: cache-read  stub call log

    def _test_run(
        self, checkout: Path, cpus: frozenset[int] = frozenset(), **overrides: str
    ):
        return self._run(
            checkout,
            "scripts/tests/code/wrapper.sh",
            RUN_SCRIPT,
            cpus=cpus,
            **overrides,
        )

    @staticmethod
    def _runner_exec(calls: list[str]) -> str:
        execs = [call for call in calls if call.startswith("docker exec --workdir ")]
        if len(execs) != 1:
            raise AssertionError(f"expected one runner exec, got {calls}")
        return execs[0]

    @staticmethod
    def _tmpdir(checkout: Path) -> str:
        digest = hashlib.sha256(str(checkout).encode()).hexdigest()[:16]
        return f"/tmp/infinito-test/{digest}"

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
        self.assertEqual(_runner_in(primary_exec), _runner_in(linked_exec))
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
        self.assertEqual(_runner_in(self._runner_exec(test_calls)), _runner_in(call))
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
        return _runner_in(self._runner_exec(test_calls))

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
