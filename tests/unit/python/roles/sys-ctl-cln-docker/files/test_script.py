import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-cln-docker/files/shell/script.sh"
FAKE = Path(__file__).with_name("fake_command.sh")


def cleanup_calls(pcent: int) -> list[str]:
    """
    Args:
        pcent: usage percent the only filesystem reports.

    Returns:
        Every ``container`` call of the cleanup with a limit of 85 percent.
    """
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("container", "systemctl", "df"):
            shutil.copy(FAKE, Path(tmp, name))
            Path(tmp, name).chmod(0o755)
        log = Path(tmp, "calls.log")
        env = {
            **os.environ,
            "PATH": f"{tmp}:{os.environ['PATH']}",
            "FAKE_LOG": str(log),
            "FAKE_PCENT": str(pcent),
            "SYS_SERVICE_CLEANUP_ANONYMOUS_VOLUMES": "anon.service",
        }
        subprocess.run(["sh", str(SCRIPT), "85"], env=env, check=True, capture_output=True)
        return [
            line.removeprefix("container ")
            for line in log.read_text(encoding="utf-8").splitlines()
            if line.startswith("container ")
        ]


class TestDockerCleanup(unittest.TestCase):
    def test_stopped_compose_containers_survive_a_full_disk(self):
        calls = cleanup_calls(97)
        self.assertNotIn("system prune -a -f", calls)
        self.assertIn(
            "container prune -f --filter label!=com.docker.compose.project", calls
        )
        self.assertIn("image prune -a -f", calls)

    def test_below_the_limit_only_dangling_images_go(self):
        calls = cleanup_calls(40)
        self.assertIn("image prune -f", calls)
        self.assertNotIn("image prune -a -f", calls)
        self.assertIn(
            "container prune -f --filter label!=com.docker.compose.project", calls
        )


if __name__ == "__main__":
    unittest.main()
