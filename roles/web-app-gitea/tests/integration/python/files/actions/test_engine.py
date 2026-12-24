from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-gitea/files/shell/actions/engine.sh"

DAEMON = """#!/bin/sh
echo "daemon $* sees $(ls "${GITEA_ACTIONS_CLIENT_DIR}" | wc -l) old keys" >>"${STUB_DIR}/calls"
[ -z "${DAEMON_FAILS}" ] || exit 3
mkdir -p "${DOCKER_TLS_CERTDIR}/client"
echo new >"${DOCKER_TLS_CERTDIR}/client/key.pem"
sleep 1
: >"${STUB_DIR}/ready"
[ -z "${LOAD_FAILS}" ] || exit 0
until [ -s "${GITEA_ACTIONS_CLIENT_DIR}/key.pem" ]; do sleep 0.1; done
echo "keys $(cat "${GITEA_ACTIONS_CLIENT_DIR}/key.pem")" >>"${STUB_DIR}/calls"
[ -n "${STOPPED}" ] || exit 7
trap 'echo "stop sees $(ls "${GITEA_ACTIONS_CLIENT_DIR}" | wc -l) keys" >>"${STUB_DIR}/calls"; exit 0' TERM
kill "${PPID}"
sleep 5 &
wait
"""

CLIENT = """#!/bin/sh
[ -e "${STUB_DIR}/ready" ] || exit 1
[ "$1" = image ] || exit 0
echo "$* with $(ls "${GITEA_ACTIONS_CLIENT_DIR}" | wc -l) keys" >>"${STUB_DIR}/calls"
[ -z "${LOAD_FAILS}" ] || exit 4
"""


class TestActionsEngineScript(unittest.TestCase):
    def run_script(self, **env: str) -> tuple[int, list[str]]:
        """
        Args:
            env: the environment on top of the stubs of the daemon and client.

        Returns:
            The exit code of the script and the recorded calls in order.
        """
        with tempfile.TemporaryDirectory() as tmp:
            stubs = Path(tmp)
            for name, body in (
                ("dockerd-entrypoint.sh", DAEMON),
                ("docker", CLIENT),
            ):
                (stubs / name).write_text(body)
                (stubs / name).chmod(0o755)
            client = stubs / "client"
            client.mkdir()
            (client / "key.pem").write_text("of an earlier start\n")
            done = subprocess.run(
                ["sh", str(SCRIPT), "--bridge=none"],
                env={
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "STUB_DIR": tmp,
                    "DAEMON_FAILS": "",
                    "LOAD_FAILS": "",
                    "STOPPED": "",
                    "DOCKER_TLS_CERTDIR": str(stubs / "certs"),
                    "GITEA_ACTIONS_CLIENT_DIR": str(client),
                    **env,
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            calls = stubs / "calls"
            calls.touch()
            recorded = calls.read_text()  # nocheck: cache-read  tempdir fixture
            return done.returncode, recorded.splitlines()

    def test_a_runner_gets_its_keys_only_once_the_job_image_is_there(self) -> None:
        code, calls = self.run_script(GITEA_ACTIONS_JOB_ARCHIVE="/images/job.tar")
        self.assertEqual(
            calls,
            [
                "daemon --bridge=none sees 0 old keys",
                "image load --input /images/job.tar with 0 keys",
                "keys new",
            ],
        )
        self.assertEqual(code, 7, "the script must end with its daemon")

    def test_an_engine_told_to_stop_takes_its_keys_back_first(self) -> None:
        _code, calls = self.run_script(
            GITEA_ACTIONS_JOB_ARCHIVE="/images/job.tar", STOPPED="1"
        )
        self.assertEqual(calls[-2:], ["keys new", "stop sees 0 keys"])

    def test_an_engine_without_the_job_image_ends_the_script(self) -> None:
        code, _calls = self.run_script(
            GITEA_ACTIONS_JOB_ARCHIVE="/images/job.tar", LOAD_FAILS="1"
        )
        self.assertEqual(code, 4, "the script must end with the failed load")

    def test_a_daemon_that_dies_early_ends_the_script(self) -> None:
        code, calls = self.run_script(
            GITEA_ACTIONS_JOB_ARCHIVE="/images/job.tar", DAEMON_FAILS="1"
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, ["daemon --bridge=none sees 0 old keys"])

    def test_without_an_archive_nothing_starts(self) -> None:
        code, calls = self.run_script()
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
