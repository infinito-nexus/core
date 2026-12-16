from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

PLAY = PROJECT_ROOT / "playbooks" / "workspace" / "target-ca.yml"
PEM = "-----BEGIN CERTIFICATE-----\nTUlJQmZha2Vyb290\n-----END CERTIFICATE-----\n"
LINE = re.compile(
    r"WORKSPACE_TARGET_CA,([^,\s]+),([A-Za-z0-9+/]+={0,2})(?![A-Za-z0-9+/=])"
)


def _playbook() -> str:
    beside = Path(sys.executable).parent / "ansible-playbook"
    return str(beside) if beside.is_file() else shutil.which("ansible-playbook") or ""


@unittest.skipUnless(_playbook(), "ansible-playbook is required")
class TargetCaPlayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.workdir = Path(self.scratch.name)
        self.cert = self.workdir / "root-ca.crt"
        self.cert.write_text(PEM, encoding="utf-8")

    def play(self, tls_mode: str, playbook: Path, cert: Path):
        """Args:
            tls_mode: the ``TLS_MODE`` of the one inventory host.
            playbook: the play to run.
            cert: the root CA path the play reads.

        Returns:
            The finished run against ``localhost`` over the local connection,
            with the core ``ansible.cfg`` and its yaml result format.
        """
        inventory = self.workdir / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "all": {
                        "hosts": {
                            "localhost": {
                                "ansible_connection": "local",
                                "ansible_python_interpreter": sys.executable,
                                "TLS_MODE": tls_mode,
                            }
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        extra = self.workdir / "extra.json"
        extra.write_text(
            json.dumps({"CA_ROOT": {"cert_host": str(cert)}}),
            encoding="utf-8",
        )
        return subprocess.run(
            [
                _playbook(),
                "-i",
                str(inventory),
                "-e",
                f"@{extra}",
                str(playbook),
                "--limit",
                "localhost",
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.workdir / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.workdir / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
                "PYTHONPATH": str(PROJECT_ROOT),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )

    def published(self, run) -> list[tuple[str, str]]:
        return [
            (match.group(1), base64.b64decode(match.group(2)).decode())
            for match in map(LINE.search, run.stdout.splitlines())
            if match
        ]

    def test_a_self_signed_host_publishes_its_root_ca_on_one_line(self) -> None:
        run = self.play("self_signed", PLAY, self.cert)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.published(run), [("localhost", PEM)])

    def test_a_letsencrypt_host_publishes_nothing(self) -> None:
        run = self.play("letsencrypt", PLAY, self.cert)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertNotIn("WORKSPACE_TARGET_CA", run.stdout)

    def test_a_missing_root_ca_names_itself_and_passes(self) -> None:
        run = self.play("self_signed", PLAY, self.workdir / "absent.crt")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.published(run), [])
        self.assertIn("WORKSPACE_TARGET_CA_UNREADABLE,localhost,", run.stdout)

    def test_negative_control_an_ungated_play_publishes_under_letsencrypt(
        self,
    ) -> None:
        source = read_text(str(PLAY))
        gate = "      when: (TLS_MODE | lower) == 'self_signed'\n"
        self.assertIn(gate, source)
        planted = self.workdir / "target-ca.yml"
        planted.write_text(source.replace(gate, ""), encoding="utf-8")
        run = self.play("letsencrypt", planted, self.cert)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.published(run), [("localhost", PEM)])


if __name__ == "__main__":
    unittest.main()
