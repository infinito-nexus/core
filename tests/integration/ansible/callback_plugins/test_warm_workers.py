# covers: ansible.cfg plugins/callback/warm_workers.py utils/cache/forks.py
"""The parent of a play loads once what each of its workers needs."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
PLAY = Path(__file__).with_name("fixtures") / "play.yml"
PLUGINS = PROJECT_ROOT / "tests" / "utils" / "ansible" / "warm_workers"
ANSWER = re.compile(r"\b(first|second)=(True|False)")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestWarmWorkers(unittest.TestCase):
    def play(self, **environment: str) -> tuple[list[tuple[str, str]], int]:
        """Args:
            environment: what differs from a run with the project settings.

        Returns:
            Whether each read of a roles directory found it built, in play
            order, and how many processes imported the filter plugin.
        """
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("first", "second"):
            (base / name).mkdir()
        imports = base / "imports"
        result = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                "localhost,",
                str(PLAY),
                "-e",
                f"first_roles={base / 'first'} second_roles={base / 'second'}",
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_FILTER_PLUGINS": str(PLUGINS / "filter_plugins"),
                "ANSIBLE_HOME": str(base / "ansible-home"),
                "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
                "ANSIBLE_LOOKUP_PLUGINS": str(PLUGINS / "lookup_plugins"),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
                "IMPORT_LOG": str(imports),
                **environment,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return ANSWER.findall(result.stdout), len(read_text(str(imports)).split())

    def test_a_worker_finds_what_an_earlier_worker_needed(self) -> None:
        answers, imports = self.play()
        self.assertEqual(
            [
                ("first", "False"),
                ("first", "True"),
                ("second", "False"),
                ("second", "True"),
            ],
            answers,
        )
        self.assertEqual(1, imports)

    def test_without_the_plugin_every_worker_starts_cold(self) -> None:
        answers, imports = self.play(ANSIBLE_CALLBACKS_ENABLED="timer")
        self.assertEqual({"False"}, {found for _, found in answers})
        self.assertEqual(4, len(answers))
        self.assertEqual(3, imports)


if __name__ == "__main__":
    unittest.main()
