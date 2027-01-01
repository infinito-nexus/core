# covers: roles/svc-ai-agent-broker/files/shell/pods/**
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

PROGRAMS = PROJECT_ROOT / "roles/svc-ai-agent-broker/files/shell/pods"
STUB = Path(__file__).with_name("fixtures") / "wget.sh"
KEY = "k-$HOME`id`\\n"
CONFIG = '{"model": "a \\"b\\" $(id) \\\\ %s"}'


class StepCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.handover = self.root / "handover"

    def run_program(
        self, name: str, *arguments: str, **environment: str
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            name: the file of the program.
            arguments: what it is given.
            environment: what it finds beside the path.

        Returns:
            The finished run.
        """
        return subprocess.run(
            ["sh", str(PROGRAMS / name), *arguments],
            env={"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", **environment},
            capture_output=True,
            text=True,
            check=False,
        )


class TestStartAgent(StepCase):
    def start(self, *command: str) -> subprocess.CompletedProcess[str]:
        self.handover.write_text(f"{KEY}\n{CONFIG}\n")
        config = str(self.root / "new" / "config.json")
        return self.run_program(
            "start_agent.sh", str(self.handover), "AGENT_KEY", config, *command
        )

    def test_the_agent_finds_its_key_and_its_config_as_they_were_sent(self) -> None:
        done = self.start("sh", "-c", 'printf %s "$AGENT_KEY"')
        self.assertEqual((0, KEY), (done.returncode, done.stdout), done.stderr)
        written = self.root / "new" / "config.json"
        self.assertEqual(CONFIG, read_text(str(written)))

    def test_the_arguments_of_the_image_arrive_one_by_one(self) -> None:
        done = self.start("printf", "[%s]", "a b", "$(id)", "")
        self.assertEqual("[a b][$(id)][]", done.stdout)

    def test_an_agent_without_its_key_does_not_start(self) -> None:
        for handed, missing in (
            ("", ""),
            ("\n\n", "no key"),
            (f"{KEY}\n\n", "no config"),
        ):
            with self.subTest(handed):
                self.handover.write_text(handed)
                done = self.run_program(
                    "start_agent.sh", str(self.handover), "AGENT_KEY", "c", "echo", "up"
                )
                self.assertNotEqual(0, done.returncode)
                self.assertEqual("", done.stdout)
                self.assertIn(missing, done.stderr)


class TestFetchKey(StepCase):
    def fetch(self, answers_at: int) -> subprocess.CompletedProcess[str]:
        """
        Args:
            answers_at: the try at which the broker knows the agent.

        Returns:
            The run, which asks three times at most.
        """
        (self.root / "bin").mkdir()
        shutil.copy(STUB, self.root / "bin/wget")
        (self.root / "bin/wget").chmod(0o755)
        (self.root / "bin/sleep").symlink_to(shutil.which("true"))
        return self.run_program(
            "fetch_key.sh",
            "http://broker/agent/a",
            str(self.handover),
            "3",
            ANSWERS_AT=str(answers_at),
            TRIES=str(self.root / "tries"),
        )

    def test_it_asks_until_the_broker_knows_the_agent(self) -> None:
        self.assertEqual(0, self.fetch(answers_at=3).returncode)
        self.assertEqual("http://broker/agent/a\n", read_text(str(self.handover)))
        self.assertEqual(0o600, self.handover.stat().st_mode & 0o777)

    def test_it_ends_with_an_error_when_the_broker_never_does(self) -> None:
        done = self.fetch(answers_at=4)
        self.assertEqual(1, done.returncode)
        self.assertIn("did not hand over", done.stderr)
        self.assertFalse(self.handover.exists())


if __name__ == "__main__":
    unittest.main()
