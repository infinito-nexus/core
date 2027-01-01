# covers: roles/web-svc-cdn/files/javascript/serve_mirror.js roles/web-svc-cdn/files/shell/build_assets.sh roles/web-svc-cdn/tests/integration/python/fixtures/image/**
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

from utils import PROJECT_ROOT

FILES = PROJECT_ROOT / "roles/web-svc-cdn/files"
TOOLS = PROJECT_ROOT / "roles/web-svc-cdn/tests/integration/python/fixtures/image"


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestServeMirror(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.mirror = self.home / "volume" / "mirror"

    def _start(self, version: str) -> tuple[subprocess.Popen[str], str]:
        """
        Args:
            version: the version of the package that the app declares.

        Returns:
            The program, and the first line it says, empty when it ends without one.
        """
        app = self.home / "pkgsrc" / "app"
        app.mkdir(parents=True, exist_ok=True)
        for name in ("package.json", "package-lock.json"):
            (app / name).write_text(json.dumps({"dependencies": {"demo": version}}))
        program = subprocess.Popen(
            [
                "node",
                str(FILES / "javascript/serve_mirror.js"),
                str(FILES / "shell/build_assets.sh"),
                "0",
            ],
            env={
                "PATH": os.pathsep.join([str(TOOLS), os.environ["PATH"]]),
                "HOME": str(self.home),
                "TMPDIR": str(self.home),
                "ROLES_DIR": str(app.parent),
                "CDN_WEB_ROOT": str(self.mirror),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(program.communicate)
        self.addCleanup(program.kill)
        return program, program.stdout.readline().strip()

    def test_it_serves_what_the_build_script_made_until_it_is_told_to_end(self) -> None:
        program, said = self._start("1.0.0")
        port = said.removeprefix(f"serving {self.mirror} on ")
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/npm/demo@1.0.0/dist/app.css", timeout=10
        ) as answer:
            self.assertEqual(answer.read(), b"a {}\n")
        program.terminate()
        self.assertEqual(program.wait(timeout=10), 0)

    def test_a_build_that_fails_ends_it_before_it_serves(self) -> None:
        program, said = self._start("broken")
        self.assertEqual(said, "")
        self.assertNotEqual(program.wait(timeout=10), 0)


if __name__ == "__main__":
    unittest.main()
