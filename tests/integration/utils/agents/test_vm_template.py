from __future__ import annotations

import hashlib
import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.agents import vm_template
from utils.cache.files import read_text

_unit = importlib.import_module("tests.unit.python.utils.agents.test_vm_template")

PINS = _unit.PINS
_environment = _unit._environment
PAYLOAD = b"pinned release tarball\n"
PAYLOAD_SHA256 = hashlib.sha256(PAYLOAD).hexdigest()
POSTINST_FIXTURES = Path(__file__).parent / "fixtures" / "postinst"
_POSTINST_FAKES = ("curl", "npm", "tar")


class TestTemplate(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _spec(self, **fields) -> dict:
        spec = vm_template.load_spec(vm_template.TEMPLATE_DIR)
        spec["tools"]["act"]["sha256"] = "cd" * 32
        spec.update(fields)
        return spec

    def _postinst(self, delivered: bytes) -> subprocess.CompletedProcess:
        """Args:
            delivered: bytes the faked curl writes for every download.

        Returns:
            The finished postinst run with curl, npm and tar faked and every
            download pinned to ``PAYLOAD``.
        """
        spec = self._spec()
        spec["tools"]["act"]["sha256"] = PAYLOAD_SHA256
        pins = {"claude-code": ("@anthropic-ai/claude-code", "1.2.3", PAYLOAD_SHA256)}
        files = vm_template.mkosi_files(spec, pins)
        tools = self.tmp / "bin"
        tools.mkdir()
        for name in _POSTINST_FAKES:
            (tools / name).symlink_to(POSTINST_FIXTURES / f"{name}.sh")
        payload = self.tmp / "payload"
        payload.write_bytes(delivered)
        postinst = self.tmp / "mkosi.postinst.chroot"
        postinst.write_text(files["mkosi.postinst.chroot"], encoding="utf-8")
        return subprocess.run(
            ["sh", str(postinst)],
            capture_output=True,
            text=True,
            check=False,
            env={
                **_environment(files["mkosi.conf"]),
                "VM_DOWNLOAD_DIR": str(self.tmp / "downloads"),
                "PATH": f"{tools}:{os.environ['PATH']}",
                "STUB_PAYLOAD": str(payload),
                "STUB_NPM_LOG": str(self.tmp / "npm.log"),
                "STUB_TAR_LOG": str(self.tmp / "tar.log"),
            },
        )

    def _calls(self, tool: str) -> list[str]:
        log = self.tmp / f"{tool}.log"
        return read_text(str(log)).splitlines() if log.exists() else []

    def test_postinst_installs_verified_downloads_without_package_scripts(self):
        run = self._postinst(PAYLOAD)
        self.assertEqual(run.returncode, 0, run.stderr)
        download = self.tmp / "downloads"
        self.assertEqual(
            self._calls("npm"),
            [f"install --global --ignore-scripts {download}/claude-code-1.2.3.tgz"],
        )
        tar = " ".join(self._calls("tar")).split()
        self.assertIn(f"{download}/act.tgz", tar)
        self.assertIn(self._spec()["tools"]["act"]["binary"], tar)
        self.assertFalse(download.exists())

    def test_negative_control_download_off_its_pin_stops_before_npm(self):
        run = self._postinst(PAYLOAD + b"tampered")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(self._calls("npm"), [])

    def test_image_is_credential_free_and_versioned(self):
        spec = self._spec()
        files = vm_template.mkosi_files(spec, PINS)
        buildroot = self.tmp / "buildroot"
        (buildroot / "etc" / "ssh").mkdir(parents=True)
        (buildroot / "etc" / "machine-id").write_text("0123abcd\n", encoding="utf-8")
        (buildroot / "etc" / "ssh" / "ssh_host_ed25519_key").write_text(
            "key", encoding="utf-8"
        )
        finalize = self.tmp / "mkosi.finalize"
        finalize.write_text(files["mkosi.finalize"], encoding="utf-8")
        subprocess.run(
            ["sh", str(finalize)],
            check=True,
            env={
                **_environment(files["mkosi.conf"]),
                "BUILDROOT": str(buildroot),
                "PATH": os.environ["PATH"],
            },
        )
        self.assertEqual(read_text(str(buildroot / "etc" / "machine-id")), "")
        self.assertEqual(list((buildroot / "etc" / "ssh").iterdir()), [])
        self.assertEqual(
            read_text(str(buildroot / vm_template.VERSION_FILE.lstrip("/"))),
            f"{spec['version']}\n",
        )
        self.assertIn(spec["snapshot"], files["mkosi.conf"])
        self.assertNotIn("cloud-init", spec["apt"])
        self.assertNotIn("openssh-server", spec["apt"])
        self.assertIn(
            f'template_version: "{spec["version"]}"', vm_template.incus_metadata(spec)
        )


if __name__ == "__main__":
    unittest.main()
