from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-xwiki/files/shell/rescue_extensions.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PROPERTIES = "/usr/local/tomcat/webapps/ROOT/WEB-INF/xwiki.properties"
HOST_TOOLS = ("bash", "cat", "grep", "head", "ls", "mkdir", "sed", "sh")
REPOSITORY = "extension.repositories=maven:xwiki:https://nexus.xwiki.org/"


class TestRescueExtensions(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.properties = root / "xwiki.properties"
        self.properties.write_text("\n" * 249 + f"{REPOSITORY}\n")
        source = read_text(str(SCRIPT))
        self.assertIn(PROPERTIES, source)
        self.script = root / "rescue_extensions.sh"
        self.script.write_text(source.replace(PROPERTIES, str(self.properties)))
        self.bin = root / "bin"
        self.bin.mkdir()
        for tool in HOST_TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        for probe in ("getent", "wget"):
            (self.bin / probe).symlink_to(FIXTURES / "probe.sh")
        self.diagnostics = root / "rescue diagnostics"

    def rescue(self, engine: str, address: str) -> str:
        """
        Args:
            engine: the one container program the host has.
            address: container the script asks.

        Returns:
            What the script left in the diagnostics folder.
        """
        (self.bin / engine).symlink_to(FIXTURES / "container.sh")
        done = subprocess.run(
            ["bash", str(self.script)],
            env={
                "PATH": str(self.bin),
                "XWIKI_CONTAINER_ADDRESS": address,
                "INFINITO_RESCUE_DIAGNOSTICS_DIR": str(self.diagnostics),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        left = list(self.diagnostics.iterdir())
        self.assertEqual(len(left), 1, left)
        self.assertIn(str(left[0]), done.stdout)
        return left[0].read_text()  # nocheck: cache-read tempdir

    def test_the_answers_of_both_repositories_land_in_the_diagnostics_folder(
        self,
    ) -> None:
        report = self.rescue("container", "xwiki")
        for answer in (
            "getent answered for nexus.xwiki.org",
            "getent answered for repo1.maven.org",
            "wget answered for https://nexus.xwiki.org/",
            "wget answered for https://repo1.maven.org/maven2/",
        ):
            with self.subTest(answer=answer):
                self.assertIn(answer, report)

    def test_a_repository_configured_far_down_the_file_is_still_reported(self) -> None:
        self.assertIn(f"250:{REPOSITORY}", self.rescue("container", "xwiki"))

    def test_a_stopped_container_is_the_finding_for_both_questions(self) -> None:
        report = self.rescue("container", "stopped")
        self.assertEqual(report.count("container stopped is not running"), 2, report)

    def test_a_host_without_the_wrapper_is_asked_through_docker(self) -> None:
        self.assertIn(REPOSITORY, self.rescue("docker", "xwiki"))


if __name__ == "__main__":
    unittest.main()
