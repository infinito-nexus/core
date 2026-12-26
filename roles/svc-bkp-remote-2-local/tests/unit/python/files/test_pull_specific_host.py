from __future__ import annotations

import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.cache.files import read_text

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "svc-bkp-remote-2-local"
    / "files"
    / "python"
    / "pull_specific_host.py"
)
HOST = "192.0.2.4"
MACHINE_ID = "a" * 64
BACKUP_TYPE = "backup-docker-to-local"
OLDER = "20250101000000"
NEWEST = "20250202000000"


def _load_script() -> types.ModuleType:
    module = types.ModuleType("pull_specific_host")
    exec(compile(read_text(str(SCRIPT)), str(SCRIPT), "exec"), module.__dict__)
    return module


class PullSpecificHostTests(unittest.TestCase):
    def setUp(self) -> None:
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = root.name
        self.type_dir = f"{self.root}/{MACHINE_ID}/{BACKUP_TYPE}/"
        self.answers = {
            "sha256sum": f"{MACHINE_ID}  /etc/machine-id\n",
            "find": f"{MACHINE_ID}\n{BACKUP_TYPE}\n",
            "ls": f"{self.type_dir}{OLDER}\n{self.type_dir}{NEWEST}\n",
        }
        self.rsync_exit = 0
        self.rsync_calls: list[list[str]] = []

    def _provider(
        self, command: list[str], **_options: object
    ) -> subprocess.CompletedProcess[str]:
        if command[0] == "rsync":
            self.rsync_calls.append(command)
            return subprocess.CompletedProcess(command, self.rsync_exit)
        verb = command[-1].split()[0]
        if verb not in self.answers:
            raise subprocess.CalledProcessError(1, command, "", f"{verb}: error")
        return subprocess.CompletedProcess(command, 0, self.answers[verb], "")

    def _pull(self) -> None:
        with (
            patch.object(subprocess, "run", side_effect=self._provider),
            patch("time.sleep"),
        ):
            _load_script().pull_backups(HOST, self.root)

    def test_pulls_the_newest_version_into_the_same_path(self) -> None:
        self._pull()

        (command,) = self.rsync_calls
        self.assertEqual(
            command[-2:],
            [
                f"backup@{HOST}:{self.type_dir}{NEWEST}/",
                f"{self.type_dir}{NEWEST}",
            ],
        )
        self.assertTrue(Path(self.type_dir, NEWEST).is_dir())

    def test_links_against_the_newest_version_already_here(self) -> None:
        self._pull()
        self.assertFalse(
            [word for word in self.rsync_calls[0] if word.startswith("--link-dest")]
        )

        next_version = "20250303000000"
        self.answers["ls"] += f"{self.type_dir}{next_version}\n"
        self._pull()
        self.assertIn(f"--link-dest={self.type_dir}{NEWEST}", self.rsync_calls[1])

    def test_refuses_answers_that_are_not_plain_names(self) -> None:
        marker = f"{self.root}/marker"
        good_line = f"{self.type_dir}{NEWEST}\n"
        cases = {
            "machine id with a command": ("sha256sum", f"$(touch {marker})\n"),
            "machine id with a path": ("sha256sum", "../a" * 16),
            "empty machine id": ("sha256sum", ""),
            "type with a command": ("find", f"x; touch {marker}\n"),
            "type with a substitution": ("find", f"$(touch {marker})\n"),
            "type that climbs": ("find", "..\n"),
            "type that starts an option": ("find", "--delete\n"),
            "version with a command": ("ls", f"{self.type_dir}1$(touch {marker})\n"),
            "version with a quote": ("ls", f'{self.type_dir}1" /etc "\n'),
            "version that climbs": ("ls", f"{self.type_dir}../../{NEWEST}\n"),
            "version in another place": ("ls", f"{good_line}/etc\n"),
            "version without a name": ("ls", f"{good_line}{self.type_dir}\n"),
        }
        for name, (verb, answer) in cases.items():
            with (
                self.subTest(case=name),
                patch.dict(self.answers, {verb: answer}),
                self.assertRaises(RuntimeError),
            ):
                self._pull()
        self.assertEqual(self.rsync_calls, [])
        self.assertEqual(list(Path(self.root).iterdir()), [])

    def test_a_provider_without_backup_types_is_no_failure(self) -> None:
        self.answers["find"] = ""
        self._pull()
        self.assertEqual(self.rsync_calls, [])

    def test_a_type_without_versions_fails(self) -> None:
        self.answers["ls"] = ""
        with self.assertRaisesRegex(RuntimeError, "No remote backups found"):
            self._pull()
        self.assertEqual(self.rsync_calls, [])

    def test_a_command_the_provider_refuses_fails(self) -> None:
        del self.answers["find"]
        with self.assertRaises(subprocess.CalledProcessError):
            self._pull()
        self.assertEqual(self.rsync_calls, [])

    def test_gives_up_after_the_last_attempt(self) -> None:
        self.rsync_exit = 12
        with self.assertRaisesRegex(RuntimeError, "rsync exit 12"):
            self._pull()
        self.assertEqual(len(self.rsync_calls), _load_script().MAX_ATTEMPTS)


if __name__ == "__main__":
    unittest.main()
