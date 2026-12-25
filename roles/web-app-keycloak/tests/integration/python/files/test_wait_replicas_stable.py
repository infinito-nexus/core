import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-keycloak/files/shell/wait_replicas_stable.sh"
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "replicas.sh"


class TestWaitReplicasStable(unittest.TestCase):
    def wait(self, readings):
        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp) / "readings"
            queue.write_text("".join(f"{reading}\n" for reading in readings))
            (Path(tmp) / "container").symlink_to(CONTAINER_STUB)
            (Path(tmp) / "sleep").symlink_to(shutil.which("true"))
            return subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    **os.environ,
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "STUB_READINGS": str(queue),
                    "SVC": "keycloak",
                    "WANT": "2/2",
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            ).returncode

    def test_a_replica_that_drops_out_starts_the_count_again(self):
        steady = ["2/2", "2/2", "1/2", "2/2", "2/2", "2/2"]
        self.assertEqual(self.wait(steady), 0)
        self.assertNotEqual(self.wait([*steady[:-1], "1/2"]), 0)

    def test_a_service_that_never_reaches_its_replicas_fails(self):
        self.assertNotEqual(self.wait(["1/2"] * 10), 0)


if __name__ == "__main__":
    unittest.main()
