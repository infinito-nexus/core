"""Harness that runs the test and lint wrappers against docker and make stubs."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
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


def runner_in(call: str) -> str:
    """Return the shared runner name a docker call names.

    Args:
        call: one logged docker call.
    """
    found = re.search(r"\binfinito-test-[0-9a-f]{16}\b", call)
    if not found:
        raise AssertionError(f"no runner name in {call}")
    return found.group(0)


def _executable(path: Path, fixture: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(fixture)


class WrapperRunner:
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
            INFINITO_RUNNING_ON_ACT="false",
            INFINITO_RUNNING_ON_GITHUB="false",
            INFINITO_TEST_LEDGER="false",
            INFINITO_TEST_LEDGER_DIR=str(self.base / "ledger"),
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
