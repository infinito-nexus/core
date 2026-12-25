from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-registry-cache/files/shell/entrypoint.sh"
IMAGE_ENTRYPOINT = Path(__file__).parent / "fixtures" / "image_entrypoint.sh"
SETTINGS = {
    "CACHE_MAX_SIZE": "40g",
    "CACHE_MAX_IDLE_DAYS": "30",
    "REGISTRIES": "ghcr.io,quay.io,registry.k8s.io",
}


class TestEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.started = Path(tmp.name) / "started"

    def start(self, *args: str, **settings: str | None) -> subprocess.CompletedProcess:
        """
        Args:
            args: arguments of the service behind the image entrypoint.
            settings: settings that differ from SETTINGS, None to leave one unset.
        """
        env = {**SETTINGS, **settings}
        return subprocess.run(
            ["bash", str(SCRIPT), str(IMAGE_ENTRYPOINT), *args],
            env={
                "PATH": os.environ["PATH"],
                "STUB_STARTED": str(self.started),
                **{name: value for name, value in env.items() if value is not None},
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def lines(self) -> list[str]:
        return self.started.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_the_image_can_loop_over_every_registry_of_the_env_file(self) -> None:
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.lines()[1].split(),
            ["ghcr.io", "quay.io", "registry.k8s.io"],
            "the image splits the list at spaces, so one name would hold them all",
        )

    def test_the_image_gets_the_size_and_the_idle_window_as_nginx_reads_them(
        self,
    ) -> None:
        self.start(CACHE_MAX_SIZE="7g", CACHE_MAX_IDLE_DAYS="12")
        self.assertEqual(
            self.lines()[0].split(),
            ["max_size=7g", "inactive=12d"],
            "without its unit nginx would read the idle window as seconds",
        )

    def test_the_image_entrypoint_gets_the_arguments_of_the_service(self) -> None:
        self.start("nginx", "-g", "daemon off;")
        self.assertEqual(self.lines()[2:], ["nginx", "-g", "daemon off;"])

    def test_a_mirror_of_docker_hub_alone_needs_no_further_registry(self) -> None:
        done = self.start(REGISTRIES="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines()[1:], [""])

    def test_a_missing_setting_keeps_the_proxy_down(self) -> None:
        for name in SETTINGS:
            with self.subTest(missing=name):
                done = self.start(**{name: None})
                self.assertFalse(self.started.exists(), "the image was started")
                self.assertNotEqual(done.returncode, 0)

    def test_an_idle_window_that_is_no_number_of_days_keeps_the_proxy_down(
        self,
    ) -> None:
        for days in ("0", "-1", "30d", "1.5", "7 days"):
            with self.subTest(days=days):
                done = self.start(CACHE_MAX_IDLE_DAYS=days)
                self.assertFalse(self.started.exists(), "the image was started")
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(days, done.stderr)


if __name__ == "__main__":
    unittest.main()
