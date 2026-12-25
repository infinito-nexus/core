from __future__ import annotations

import itertools
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-runner/files/shell/entrypoint.sh"
RECORD = Path(__file__).parent / "fixtures" / "record.sh"
SCRATCH = "/tmp"
ON_PATH = ("curl", "sleep")
IN_INSTALL_DIR = ("config.sh", "run.sh")
TOKEN = "AAB$TOKEN"
REGISTRATION = {
    "RUNNER_API_TOKEN": "pat $1 'x'",
    "RUNNER_GITHUB_OWNER": "acme",
    "RUNNER_GITHUB_REPO": "widgets",
    "RUNNER_NAME": "runner one",
    "RUNNER_LABELS": "self-hosted,linux,big box",
}


class Call(NamedTuple):
    pid: int
    name: str
    args: list[str]


class TestRunnerEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        self.assertEqual(
            source.count(SCRATCH),
            1,
            "the script empties this folder; every mention of it must be replaced "
            "before a test runs it",
        )
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.script = root / "bin" / SCRIPT.name
        self.script.parent.mkdir()
        self.script.write_text(source.replace(SCRATCH, str(self.scratch)))
        for name in ON_PATH:
            (self.script.parent / name).symlink_to(RECORD)
        self.install = root / "install"
        self.install.mkdir()
        for name in IN_INSTALL_DIR:
            (self.install / name).symlink_to(RECORD)
        self.log = root / "calls.log"
        self.env = {
            "PATH": f"{self.script.parent}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_FAIL": "",
            "STUB_ANSWER": f'{{"token": "{TOKEN}", "expires_at": "2026-12-23"}}',
            **REGISTRATION,
        }

    def start(self) -> tuple[int, int]:
        """
        Returns:
            The process id the entrypoint was started with and its exit status.
        """
        with subprocess.Popen(
            ["bash", str(self.script)],
            cwd=self.install,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as process:
            process.communicate(timeout=20)
        return process.pid, process.returncode

    def calls(self) -> list[Call]:
        if not self.log.exists():
            return []
        lines = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        split = [shlex.split(line) for line in lines]
        return [Call(int(pid), name, args) for pid, name, *args in split]

    def names(self) -> list[str]:
        return [call.name for call in self.calls()]

    def call(self, name: str) -> Call:
        (found,) = [call for call in self.calls() if call.name == name]
        return found

    def test_the_registration_token_is_asked_for_the_configured_repository(
        self,
    ) -> None:
        self.start()
        args = self.call("curl").args
        self.assertIn(
            "https://api.github.com/repos/acme/widgets/actions/runners/registration-token",
            args,
        )
        self.assertIn(f"Authorization: Bearer {REGISTRATION['RUNNER_API_TOKEN']}", args)

    def test_it_registers_for_one_job_with_the_token_github_answered(self) -> None:
        self.start()
        args = self.call("config.sh").args
        options = dict(itertools.pairwise(args))
        self.assertEqual(
            {key: options.get(key) for key in ("--url", "--token", "--name")},
            {
                "--url": "https://github.com/acme/widgets",  # nocheck: url
                "--token": TOKEN,
                "--name": REGISTRATION["RUNNER_NAME"],
            },
        )
        self.assertEqual(options.get("--labels"), REGISTRATION["RUNNER_LABELS"])
        self.assertIn("--ephemeral", args)

    def test_the_registered_runner_takes_over_the_container_process(self) -> None:
        pid, code = self.start()
        self.assertEqual(code, 0)
        self.assertEqual(self.names(), ["curl", "config.sh", "run.sh"])
        self.assertEqual(
            self.call("run.sh").pid, pid, "docker stop must reach the runner itself"
        )

    def test_a_refused_token_request_registers_nothing(self) -> None:
        self.env["STUB_FAIL"] = "curl"
        _pid, code = self.start()
        self.assertNotEqual(code, 0)
        self.assertEqual(self.names(), ["curl"])

    def test_a_refused_registration_runs_no_job(self) -> None:
        self.env["STUB_FAIL"] = "config.sh"
        _pid, code = self.start()
        self.assertNotEqual(code, 0)
        self.assertEqual(self.names(), ["curl", "config.sh"])

    def test_what_the_job_before_left_is_gone_and_the_installation_stays(self) -> None:
        checkout = self.install / "_work" / "widgets" / ".git"
        checkout.mkdir(parents=True)
        (self.install / ".env").write_text("RUNNER_NAME=runner-1")
        (self.scratch / "build dir").mkdir()
        (self.scratch / "build dir" / "secret").write_text("x")
        (self.scratch / ".hidden").write_text("x")
        self.start()
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(
            sorted(path.name for path in self.install.iterdir()),
            [".env", "config.sh", "run.sh"],
        )

    def test_a_missing_registration_value_contacts_nobody(self) -> None:
        for key in REGISTRATION:
            with self.subTest(key=key):
                value = self.env.pop(key)
                _pid, code = self.start()
                self.env[key] = value
                self.assertNotEqual(code, 0)
                self.assertEqual(self.calls(), [])

    def test_a_nested_container_waits_instead_of_registering(self) -> None:
        self.env["DOCKER_IN_CONTAINER"] = "true"
        pid, code = self.start()
        self.assertEqual(code, 0)
        self.assertEqual(self.calls(), [Call(pid, "sleep", ["infinity"])])

    def test_a_nested_container_without_the_runner_binary_fails(self) -> None:
        self.env["DOCKER_IN_CONTAINER"] = "true"
        (self.install / "run.sh").unlink()
        _pid, code = self.start()
        self.assertNotEqual(code, 0)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
