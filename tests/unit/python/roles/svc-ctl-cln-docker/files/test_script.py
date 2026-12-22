import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-ctl-cln-docker/files/shell/script.sh"
FAKE = Path(__file__).with_name("fake_command.sh")


def cleanup_calls(pcent: int, anon_unit: str) -> list[str]:
    """
    Args:
        pcent: usage percent the only filesystem reports.
        anon_unit: the anonymous-volume cleanup unit; empty when switched off.

    Returns:
        Every ``container`` call of the cleanup with a limit of 85 percent.
    """
    return [
        line.removeprefix("container ")
        for line in all_calls(pcent, anon_unit)
        if line.startswith("container ")
    ]


def all_calls(pcent: int, anon_unit: str) -> list[str]:
    """
    Args:
        pcent: usage percent the only filesystem reports.
        anon_unit: the anonymous-volume cleanup unit; empty when switched off.

    Returns:
        Every faked command call of the cleanup with a limit of 85 percent.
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
            "SYS_SERVICE_CLEANUP_ANONYMOUS_VOLUMES": anon_unit,
        }
        subprocess.run(["sh", str(SCRIPT), "85"], env=env, check=True, capture_output=True)
        text = log.read_text(encoding="utf-8")  # nocheck: cache-read -- fake writes it
        return text.splitlines()


class TestDockerCleanup(unittest.TestCase):
    def test_stopped_compose_containers_survive_a_full_disk(self):
        calls = cleanup_calls(97, "anon.service")
        self.assertNotIn("system prune -a -f", calls)
        self.assertIn(
            "container prune -f --filter label!=com.docker.compose.project", calls
        )
        self.assertIn("image prune -a -f", calls)

    def test_below_the_limit_only_dangling_images_go(self):
        calls = cleanup_calls(40, "anon.service")
        self.assertIn("image prune -f", calls)
        self.assertNotIn("image prune -a -f", calls)
        self.assertIn(
            "container prune -f --filter label!=com.docker.compose.project", calls
        )

    def test_the_anonymous_volume_cleanup_runs_when_its_unit_exists(self):
        self.assertIn("systemctl start anon.service", all_calls(40, "anon.service"))

    def test_a_switched_off_anonymous_volume_cleanup_is_skipped(self):
        calls = all_calls(40, "")
        self.assertFalse([call for call in calls if call.startswith("systemctl start")])
        self.assertIn("container image prune -f", calls)


if __name__ == "__main__":
    unittest.main()
