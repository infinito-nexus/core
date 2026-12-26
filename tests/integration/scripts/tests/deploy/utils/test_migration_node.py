from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.github.variant.baseline import BASELINE_FLOOR

from ._migration_helpers import (
    COMPAT,
    FIXTURES,
    NODE_TEARDOWN,
    checkout_fixups,
    node_teardown,
    patched_compat,
    reread,
    stages_at,
    stages_here,
)

NODE = "infinito_nexus_test"
IMAGE = "ghcr.io/owner/core/test:ci-0"


def _cleanup_trap(
    root: Path, *, deploy: str = "true", docker_rc: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Args:
        root: the fixed-up stand-in baseline checkout.
        deploy: command standing in for the baseline deploy.
        docker_rc: exit status of every docker call.

    Returns:
        the run of the checkout's deploy script and every docker call and
        stack teardown its cleanup trap made, in order.
    """
    log = root / "node.log"
    log.touch()
    result = subprocess.run(
        ["bash", str(FIXTURES / "node" / "kept.sh"), str(root / NODE_TEARDOWN)],
        env={
            **{key: value for key, value in os.environ.items() if key != "BASH_ENV"},
            "NODE_LOG": str(log),
            "DOCKER_RC": str(docker_rc),
            "DEPLOY": deploy,
            "INFINITO_CONTAINER": NODE,
            "INFINITO_IMAGE": IMAGE,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return result, reread(log).splitlines()


class TestBaselineNodeKept(unittest.TestCase):
    def _fixed(self, raw: str, compat: Path = COMPAT) -> Path:
        root = Path(raw) / "baseline"
        stages_here(root)
        result = checkout_fixups(root, compat)
        self.assertEqual(result.returncode, 0, result.stderr)
        return root

    def test_a_passed_baseline_deploy_commits_the_node_before_the_teardown(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            result, calls = _cleanup_trap(self._fixed(raw))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [f"docker commit {NODE} {IMAGE}", "down"])

    def test_a_failed_commit_fails_pass1_and_still_tears_down(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            result, calls = _cleanup_trap(self._fixed(raw), docker_rc=3)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(calls, [f"docker commit {NODE} {IMAGE}", "down"])

    def test_a_failed_baseline_deploy_commits_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            result, calls = _cleanup_trap(self._fixed(raw), deploy="false")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, ["down"])

    def test_the_baseline_deploys_without_its_update_pass(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            _result, calls = _cleanup_trap(self._fixed(raw), deploy="docker")
        self.assertEqual(calls[0], "docker deploy --debug")

    def test_the_floor_release_takes_the_fixup_and_stays_valid_bash(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            if not stages_at(BASELINE_FLOOR, root):
                self.skipTest(f"{BASELINE_FLOOR} is not fetched")
            result = checkout_fixups(root, COMPAT)
            parsed = subprocess.run(
                ["bash", "-n", str(root / NODE_TEARDOWN)],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)

    def test_a_baseline_without_the_node_teardown_fails_the_fixup_loudly(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            stages_here(root)
            node_teardown(root, "exit 0\n")
            result = checkout_fixups(root, COMPAT)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("teardown", result.stderr)

    def test_negative_control_without_the_fixup_the_node_goes_uncommitted(
        self,
    ) -> None:
        source = read_text(str(COMPAT))
        dropped = source.replace("\tbaseline-node-kept\n", "")
        self.assertNotEqual(dropped, source)
        with tempfile.TemporaryDirectory() as raw:
            _empty, compat = patched_compat(raw, dropped)
            result, calls = _cleanup_trap(self._fixed(raw + "/tree", compat))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["down"])


if __name__ == "__main__":
    unittest.main()
