from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-cln-docker/files/shell/script.sh"
FIXTURES = Path(__file__).parent / "fixtures"
VOLUMES_UNIT = "sys-ctl-cln-anon-volumes.example.service"
CLEAN_VOLUMES = f"systemctl start {VOLUMES_UNIT}"
LIMIT = "85"
PRUNE_ALL_IMAGES = "container system prune -a -f"
PRUNE_DANGLING_IMAGES = "container system prune -f"


class TestDockerCleanup(unittest.TestCase):
    def clean(self, *usage: str, failing: str) -> tuple[int, list[str]]:
        """
        Args:
            usage: the ``Use%`` cell of every filesystem ``df`` lists.
            failing: the program whose calls fail.

        Returns:
            The exit status and the logged calls of systemctl and container.
        """
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            (bin_dir / "df").symlink_to(FIXTURES / "df.sh")
            for name in ("container", "systemctl"):
                (bin_dir / name).symlink_to(FIXTURES / "log_call.sh")
            log = Path(tmp) / "calls.log"
            log.touch()
            done = subprocess.run(
                ["sh", str(SCRIPT), LIMIT],
                env={
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "SYS_SERVICE_CLEANUP_ANONYMOUS_VOLUMES": VOLUMES_UNIT,
                    "STUB_DF": "\n".join(["Use%", *(f"{cell:>4}" for cell in usage)]),
                    "STUB_FAILING": failing,
                    "STUB_LOG": str(log),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = log.read_text()  # nocheck: cache-read tempdir
        return done.returncode, calls.splitlines()

    def test_one_filesystem_above_the_limit_costs_every_unused_image(self) -> None:
        code, calls = self.clean("40%", "86%", "10%", failing="")
        self.assertEqual(calls, [CLEAN_VOLUMES, PRUNE_ALL_IMAGES])
        self.assertEqual(code, 0)

    def test_a_filesystem_exactly_at_the_limit_keeps_the_unused_images(self) -> None:
        code, calls = self.clean("40%", "85%", "10%", failing="")
        self.assertEqual(calls, [CLEAN_VOLUMES, PRUNE_DANGLING_IMAGES])
        self.assertEqual(code, 0)

    def test_the_usage_is_compared_as_a_number_and_not_as_a_text(self) -> None:
        for usage, prune in (("9%", PRUNE_DANGLING_IMAGES), ("100%", PRUNE_ALL_IMAGES)):
            with self.subTest(usage=usage):
                self.assertEqual(
                    self.clean(usage, failing="")[1], [CLEAN_VOLUMES, prune]
                )

    def test_a_failing_volume_cleanup_stops_the_run_before_the_prune(self) -> None:
        code, calls = self.clean("86%", failing="systemctl")
        self.assertEqual(calls, [CLEAN_VOLUMES])
        self.assertNotEqual(code, 0, "the unit must end as failed")

    def test_a_failing_prune_is_not_reported_as_a_success(self) -> None:
        for usage in ("86%", "10%"):
            with self.subTest(usage=usage):
                code, _ = self.clean(usage, failing="container")
                self.assertNotEqual(code, 0, "the unit must end as failed")


if __name__ == "__main__":
    unittest.main()
