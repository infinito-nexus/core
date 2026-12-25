from __future__ import annotations  # noqa: N999

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/svc-ai-agent-broker/files/shell/vm-template/mkosi.finalize.sh"
)
VERSION_FILE = "/etc/infinito/vm-template-version"
VERSION = "7"


class TestFinalize(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.etc = tmp / "build root" / "etc"
        self.etc.mkdir(parents=True)
        self.env = {
            "PATH": os.environ["PATH"],
            "BUILDROOT": str(self.etc.parent),
            "VM_VERSION_FILE": VERSION_FILE,
            "VM_TEMPLATE_VERSION": VERSION,
        }

    def finalize(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(SCRIPT)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_host_keys_of_every_type_go_and_the_ssh_settings_stay(self) -> None:
        ssh = self.etc / "ssh"
        ssh.mkdir()
        for name in ("ssh_config", "sshd_config", "moduli"):
            (ssh / name).write_text("kept")
        for kind in ("rsa", "ecdsa", "ed25519"):
            (ssh / f"ssh_host_{kind}_key").write_text("private")
            (ssh / f"ssh_host_{kind}_key.pub").write_text("public")
        finalized = self.finalize()
        self.assertEqual(finalized.returncode, 0, finalized.stderr)
        self.assertEqual(
            sorted(path.name for path in ssh.iterdir()),
            ["moduli", "ssh_config", "sshd_config"],
        )

    def test_the_machine_id_of_the_build_is_emptied_but_not_removed(self) -> None:
        machine_id = self.etc / "machine-id"
        machine_id.write_text("0123456789abcdef0123456789abcdef\n")
        finalized = self.finalize()
        self.assertEqual(finalized.returncode, 0, finalized.stderr)
        self.assertEqual(
            machine_id.read_text(),  # nocheck: cache-read tempdir
            "",
            "every VM of the template would start with the id of the build",
        )

    def test_an_image_without_an_ssh_server_is_versioned_too(self) -> None:
        finalized = self.finalize()
        self.assertEqual(finalized.returncode, 0, finalized.stderr)
        written = self.etc.parent / VERSION_FILE.lstrip("/")
        self.assertEqual(
            written.read_text(),  # nocheck: cache-read tempdir
            f"{VERSION}\n",
        )

    def test_an_image_without_a_version_fails_the_build(self) -> None:
        del self.env["VM_TEMPLATE_VERSION"]
        self.assertNotEqual(self.finalize().returncode, 0)


if __name__ == "__main__":
    unittest.main()
