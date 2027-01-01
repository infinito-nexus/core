# covers: roles/web-svc-cdn/tests/e2e/cli/test.sh roles/web-svc-cdn/tests/integration/python/fixtures/tools/container
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-svc-cdn/tests/e2e/cli/test.sh"
TOOLS = Path(__file__).parent / "fixtures" / "tools"
POD = "web-svc-cdn/build"


class TestRoleCheck(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.host = Path(scratch.name, "host")
        self.pod = Path(scratch.name, "pod")

    def check(self, **pod: str) -> int:
        """
        Args:
            pod: the variables that a deploy into a cluster adds.

        Returns:
            How the check of the role ends.
        """
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": os.pathsep.join([str(TOOLS), os.environ["PATH"]]),
                "POD": POD,
                "CDN_TEST_FLAVOR": "internal",
                "CDN_TEST_IS_STACK_HOST": "true",
                "CDN_TEST_STACK_DIR": str(self.host / "stack"),
                "CDN_TEST_WEB_ROOT": str(self.host),
                **pod,
            },
            capture_output=True,
            check=False,
        ).returncode

    def test_a_cluster_is_judged_by_the_mirror_in_the_pod(self) -> None:
        pod = {"CDN_TEST_POD": POD, "CDN_TEST_POD_WEB_ROOT": str(self.pod)}
        (self.host / "npm").mkdir(parents=True)
        self.assertEqual((0, 1), (self.check(), self.check(**pod)))
        (self.host / "npm").rmdir()
        (self.pod / "npm").mkdir(parents=True)
        self.assertEqual((1, 0), (self.check(), self.check(**pod)))


if __name__ == "__main__":
    unittest.main()
