from __future__ import annotations

import importlib
import unittest
from pathlib import Path

from utils.cache.files import read_text

FILES = "roles.web-app-semaphore.tests.integration.python.files"
ScriptRunner = importlib.import_module(f"{FILES}._script_shims").ScriptRunner
WORKSPACE_ID = importlib.import_module(f"{FILES}._semaphore_fake").WORKSPACE_ID
OTHER = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
PROGRAM = Path(__file__).with_name("_handed_over.py")


class TestMemberships(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = ScriptRunner()
        self.addCleanup(self.runner.cleanup)
        folder = "roles/web-app-keycloak/files/python/workspace"
        (self.runner.src / folder).mkdir(parents=True)
        (self.runner.src / folder / "memberships.py").symlink_to(PROGRAM)
        self.work = self.runner.tmp / "work"
        self.work.mkdir()
        self.secret = self.runner.tmp / "secret"

    def run_script(self, *args: str, **env: str):
        """
        Args:
            args: the command line.
            env: the task environment besides the client secret.

        Returns:
            The completed script.
        """
        task = {
            "KC_CLIENT_SECRET": "clientsecret",
            "TMPDIR": str(self.work),
            "HANDED_OVER": str(self.secret),
            **env,
        }
        return self.runner.run("memberships.sh", task, args)

    def test_the_program_gets_the_list_and_the_secret_as_a_private_file(self) -> None:
        listed = f"{WORKSPACE_ID},{OTHER}"
        run = self.run_script(WORKSPACES=listed)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [listed, "False"])
        self.assertEqual(read_text(str(self.secret)), "clientsecret")
        self.assertEqual(self.secret.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_a_malformed_list_is_refused_before_the_program_runs(self) -> None:
        for value in ("", "all", f"{WORKSPACE_ID},", f"{WORKSPACE_ID} {OTHER}"):
            with self.subTest(value):
                run = self.run_script(WORKSPACES=value)
                self.assertEqual((run.returncode, run.stdout), (2, ""), run.stderr)
                self.assertIn("memberships.sh: WORKSPACES is", run.stderr)

    def test_an_argument_is_refused(self) -> None:
        run = self.run_script("extra", WORKSPACES=WORKSPACE_ID)
        self.assertEqual((run.returncode, run.stdout), (2, ""), run.stderr)


if __name__ == "__main__":
    unittest.main()
