from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-xwiki/files/shell/debug_superadmin.sh"
CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
CFG = "/usr/local/tomcat/webapps/ROOT/WEB-INF/xwiki.cfg"
PROBE = {
    "status": "401",
    "redirected": "no",
    "url": "https://wiki.example.org/xwiki/bin/get?a=$HOME",
    "www_authenticate": 'Basic realm="XWiki"',
    "content_type": "text/html; charset=UTF-8",
    "content": "<h1>401  -  Unauthorized</h1>",
}


class TestDebugSuperadmin(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cfg = root / "xwiki.cfg"
        source = read_text(str(SCRIPT))
        self.assertIn(CFG, source)
        self.script = source.replace(CFG, str(self.cfg))
        (root / "bin").mkdir()
        (root / "bin/container").symlink_to(CONTAINER)
        self.env = {"PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"}

    def debug(self, container: str, password: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                *("bash", "-c", self.script, "debug_superadmin.sh"),
                *(*PROBE.values(), container),
            ],
            input=password,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def report(self, container: str, password: str) -> dict[str, str]:
        done = self.debug(container, password)
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(
            line.split("=", 1)
            for line in done.stdout.splitlines()
            if not line.startswith("===")
        )

    def test_every_answer_of_the_probe_is_reported_under_its_name(self) -> None:
        report = self.report("xwiki", "secret")
        self.assertEqual({name: report[name] for name in PROBE}, PROBE)

    def test_the_password_of_neither_side_is_printed(self) -> None:
        self.cfg.write_text("xwiki.superadminpassword=in the wiki\n")
        done = self.debug("xwiki", "in the inventory")
        self.assertIn("container_hash=", done.stdout)
        for password in ("in the wiki", "in the inventory"):
            with self.subTest(password=password):
                self.assertNotIn(password, done.stdout + done.stderr)

    def test_a_wiki_without_its_configuration_is_called_out(self) -> None:
        self.assertEqual(
            self.report("xwiki", "secret")["container_hash"], "<missing-xwiki.cfg>"
        )

    def test_a_stopped_container_does_not_hide_the_rest_of_the_report(self) -> None:
        done = self.debug("stopped", "secret")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stdout, r"ansible_hash=[0-9a-f]{64}\n$")

    def test_a_password_that_did_not_arrive_is_named_as_the_reason(self) -> None:
        done = self.debug("xwiki", "")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("superadmin password must arrive on stdin", done.stderr)


if __name__ == "__main__":
    unittest.main()
