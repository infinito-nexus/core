import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/bootstrap_swarm_poll.sh"
STUBS = Path(__file__).parent / "fixtures"
FORMER, TOKEN = "f" * 32, "0123456789abcdef" * 2


class TestBootstrapSwarmPoll(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "container").symlink_to(STUBS / "service.sh")
        (self.dir / "sleep").symlink_to(STUBS / "sleep.sh")
        self.say("former", FORMER)

    def say(self, name, *lines):
        text = "".join(f"matomo_bootstrap.1@node-1    | {line}\n" for line in lines)
        (self.dir / f"{name}.log").write_text(text)

    def poll(self, deadline):
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                **os.environ,
                "PATH": f"{self.dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_DIR": str(self.dir),
                "SERVICE_REF": "matomo_bootstrap",
                "DEADLINE_S": deadline,
                "POLL_DELAY_S": "5",
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        calls = self.dir / "calls"
        return done, calls.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_the_token_of_the_restarted_installer_is_returned_once_it_shows(self):
        self.say("run", "installing")
        self.say("next", "installing", TOKEN, f"build {FORMER} done")
        done, calls = self.poll(deadline="60")
        self.assertEqual((done.returncode, done.stdout), (0, f"{TOKEN}\n"), done.stderr)
        self.assertEqual(
            calls, ["service update", "service logs", "wait", "service logs"]
        )

    def test_an_installer_without_a_token_fails_with_its_log_but_no_secret(self):
        self.say("run", f"step 3 refused, token_auth={TOKEN}")
        done, _calls = self.poll(deadline="0")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")
        self.assertIn("step 3 refused", done.stderr)
        self.assertNotIn(TOKEN, done.stderr)


if __name__ == "__main__":
    unittest.main()
