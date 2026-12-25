from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-proxmox/files/shell/templates.sh"
FIXTURES = Path(__file__).parent / "fixtures"
IMAGE = b"cloud image\n"
MARKER = f"image-sha256={hashlib.sha256(IMAGE).hexdigest()}"
KVM = "9000"
EMULATED = "9001"
STALE = "template: 1\ndescription: image-sha256=earlier\n"


class TestTemplates(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.vms = root / "vms"
        self.vms.mkdir()
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.log = root / "log"
        self.log.touch()
        self.image = root / "image"
        self.image.write_bytes(IMAGE)
        tools = root / "bin"
        tools.mkdir()
        for name in ("curl", "qm"):
            (tools / name).symlink_to(FIXTURES / f"{name}.sh")
        self.settings = {
            "PROXMOX_STORAGE": "local",
            "PROXMOX_BRIDGE": "vmbr0",
            "PROXMOX_IMAGE_URL": "https://cloud.example.org/image.qcow2",
            "PROXMOX_IMAGE_SHA256": MARKER.split("=")[1],
            "PROXMOX_TEMPLATE_KVM": KVM,
            "PROXMOX_TEMPLATE_EMULATED": EMULATED,
        }
        self.env = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(self.scratch),
            "STUB_LOG": str(self.log),
            "STUB_VMS": str(self.vms),
            "STUB_DOWNLOAD": str(self.image),
            "STUB_QM_FAILS": "",
        }

    def deploy(self, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(SCRIPT)],
            env={**self.env, **self.settings, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def configs(self) -> dict[str, str]:
        return {
            vm.name: vm.read_text()  # nocheck: cache-read tempdir
            for vm in self.vms.iterdir()
        }

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def test_the_deploy_after_an_interrupted_import_completes_the_template(
        self,
    ) -> None:
        broken = self.deploy(STUB_QM_FAILS="--scsi0")
        self.assertNotEqual(broken.returncode, 0, broken.stdout)
        self.assertNotIn("[CHANGED]", broken.stdout)
        repaired = self.deploy()
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        for vm in (KVM, EMULATED):
            with self.subTest(vm=vm):
                config = self.configs()[vm]
                self.assertIn("template: 1\n", config)
                self.assertIn("scsi0: local:0,import-from=", config)

    def test_an_old_template_survives_an_image_that_cannot_be_used(self) -> None:
        old = {KVM: STALE, EMULATED: STALE}
        for vm, config in old.items():
            (self.vms / vm).write_text(config)
        tampered = self.image.with_name("tampered")
        tampered.write_bytes(IMAGE + b"tampered")
        for name in ("tampered", "missing"):
            with self.subTest(image=name):
                done = self.deploy(STUB_DOWNLOAD=str(self.image.with_name(name)))
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertEqual(self.configs(), old)

    def test_the_image_does_not_stay_in_the_temporary_folder(self) -> None:
        for fails in ("", "--ide2"):
            with self.subTest(fails=fails):
                (self.vms / KVM).unlink(missing_ok=True)
                self.deploy(STUB_QM_FAILS=fails)
                self.assertIn("curl", " ".join(self.calls()))
                left = list(self.scratch.rglob("*"))  # nocheck: project-walk tempdir
                self.assertEqual(left, [])

    def test_one_id_for_both_templates_is_refused_before_a_vm_is_touched(self) -> None:
        done = self.deploy(PROXMOX_TEMPLATE_EMULATED=KVM)
        self.assertNotEqual(done.returncode, 0, "the second replaced the first")
        self.assertIn(KVM, done.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_setting_that_arrived_empty_is_named_before_a_vm_is_touched(
        self,
    ) -> None:
        for name in self.settings:
            with self.subTest(name=name):
                done = self.deploy(**{name: ""})
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn(name, done.stderr)
                self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
