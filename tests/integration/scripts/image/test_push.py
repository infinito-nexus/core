from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from ._checkout import DISTRO, loaded_env, loaded_in, toolchain_checkout

DOCKER_STUB = Path(__file__).parent / "fixtures" / "push-docker.sh"
SCRIPTS = ("scripts/image/push.sh", "scripts/meta/resolve/repository/owner.sh")
PARENT_STUB = "#!/usr/bin/env bash\necho probe/parent:stable\n"
TOKEN = "probe-job-token"


class TestPush(unittest.TestCase):
    def _push(self, use_token: str) -> tuple[str, str]:
        """
        Args:
            use_token: ``true`` for a build that may read the job token.

        Returns:
            The docker call and the ``NIX_CONFIG`` docker found in its
            environment.
        """
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            (base / "bin").mkdir()
            (base / "bin" / "docker").symlink_to(DOCKER_STUB)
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
            done = subprocess.run(
                ["bash", str(checkout / "scripts/image/push.sh")],
                cwd=checkout,
                env=loaded_in(checkout, env),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            return read_text(env["STUB_LOG"]), read_text(env["STUB_SECRET"])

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
