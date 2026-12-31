from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import read_text

from ._checkout import DISTRO, loaded_env, loaded_in, toolchain_checkout

if TYPE_CHECKING:
    from collections.abc import Iterator

FIXTURES = Path(__file__).parent / "fixtures"
DOCKER_STUB = FIXTURES / "push-docker.sh"
ENDLESS_BUILD = FIXTURES / "endless-build.sh"
SCRIPTS = ("scripts/image/push.sh", "scripts/meta/resolve/repository/owner.sh")
PARENT_STUB = "#!/usr/bin/env bash\necho probe/parent:stable\n"
TOKEN = "probe-job-token"


@contextlib.contextmanager
def _prepared(docker: Path, use_token: str) -> Iterator[tuple[Path, dict[str, str]]]:
    """
    Args:
        docker: the program that stands in for docker.
        use_token: ``true`` for a build that may read the job token.

    Yields:
        A checkout and the environment ``push.sh`` runs in there.
    """
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        (base / "bin").mkdir()
        (base / "bin" / "docker").symlink_to(docker)
        checkout = toolchain_checkout(base, SCRIPTS)
        parent = checkout / "scripts/meta/resolve/image/parent.sh"
        parent.write_text(PARENT_STUB)
        parent.chmod(0o755)
        env = loaded_env(
            base,
            STUB_SECRET=str(base / "secret"),
            MATRIX_DISTRO=DISTRO,
            IMAGE_ARCH="amd64",
            IMAGE_DIGEST_DIR=str(base / "digests"),
            BUILD_CONTEXT_DIR=".",
            GITHUB_REPOSITORY="example/core",
            USE_NIX_TOKEN=use_token,
            EXPORT_BUILD_CACHE="false",
            NIX_GITHUB_TOKEN=TOKEN,
            MAX_ATTEMPTS="1",
            ATTEMPT_TIMEOUT="60s",
        )
        yield checkout, loaded_in(checkout, env)


def _running(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text()  # nocheck: cache-read  live
    except FileNotFoundError:
        return False
    return state.rpartition(")")[2].split()[0] != "Z"


class TestPush(unittest.TestCase):
    def _push(self, use_token: str) -> tuple[str, str]:
        """
        Args:
            use_token: ``true`` for a build that may read the job token.

        Returns:
            The docker call and the ``NIX_CONFIG`` docker found in its
            environment.
        """
        with _prepared(DOCKER_STUB, use_token) as (checkout, env):
            done = subprocess.run(
                ["bash", str(checkout / "scripts/image/push.sh")],
                cwd=checkout,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            return read_text(env["STUB_LOG"]), read_text(env["STUB_SECRET"])

    def _until(self, reached, what: str) -> None:
        end = time.monotonic() + 30
        while not reached():
            self.assertLess(time.monotonic(), end, what)
            time.sleep(0.05)

    def test_a_stopped_step_leaves_no_silent_build_behind(self) -> None:
        with _prepared(ENDLESS_BUILD, "false") as (checkout, env):
            log = Path(env["STUB_LOG"])
            step = subprocess.Popen(
                ["bash", str(checkout / "scripts/image/push.sh")],
                cwd=checkout,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._until(log.exists, "the build did not start")
            build = int(log.read_text())  # nocheck: cache-read  a scratch file
            os.killpg(step.pid, signal.SIGTERM)
            step.wait(timeout=30)
            self._until(lambda: not _running(build), "the build outlived its step")

    def test_the_job_token_reaches_the_build_as_a_secret_only(self) -> None:
        call, setting = self._push("true")
        self.assertIn("--secret id=nix_config,env=NIX_CONFIG", call)
        self.assertNotIn(TOKEN, call)
        self.assertEqual(f"access-tokens = github.com={TOKEN}", setting)

    def test_a_build_of_a_fork_gets_no_token(self) -> None:
        call, setting = self._push("false")
        self.assertNotIn("--secret", call)
        self.assertNotIn(TOKEN, call + setting)


if __name__ == "__main__":
    unittest.main()
