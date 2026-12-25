from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import select
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-proxmox/files/shell/proxmox-launcher.sh"
FIXTURES = Path(__file__).parent / "fixtures"
STUBS = {
    "curl": "curl.sh",
    "proxmox-auto-install-assistant": "log_call.sh",
    "pve-guest": "launcher/pve-guest.sh",
    "qemu-img": "launcher/qemu.sh",
    "qemu-system-x86_64": "launcher/qemu.sh",
    "ssh-keygen": "launcher/ssh-keygen.sh",
}
ISO = b"installer\n"
FQDN = "pve.example.org"
OVERLAY = "overlay.qcow2"
FIRST_BOOT_VALUES = "first-boot.env"
KEPT = (
    OVERLAY,
    FIRST_BOOT_VALUES,
    "ssh/id_ed25519",
    "ssh/host_ed25519",
    "ssh/known_hosts",
)


class _Launcher(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.guest = root / "guest"
        self.base = root / "base"
        self.share = root / "share"
        tools = root / "bin"
        for folder in (self.guest, self.base, self.share, tools):
            folder.mkdir()
        for name, stub in STUBS.items():
            (tools / name).symlink_to(FIXTURES / stub)
        self.log = root / "log"
        self.log.touch()
        (root / "installer.iso").write_bytes(ISO)
        self.pin(hashlib.sha256(ISO).hexdigest())
        (self.share / "answer.toml").write_text('hash = "@ROOT_PASSWORD_HASHED@"\n')
        (self.share / "first-boot.sh").write_text("#!/bin/sh\n")
        self.guest_settings = {
            "PROXMOX_GUEST_DIR": str(self.guest),
            "PROXMOX_GUEST_BASE_DIR": str(self.base),
            "PROXMOX_GUEST_NODE": "pve",
            "PROXMOX_GUEST_FQDN": FQDN,
            "PROXMOX_GUEST_CPUS": "2",
            "PROXMOX_GUEST_MEMORY": "4g",
            "PROXMOX_GUEST_SSH_PORT": "2222",
            "PROXMOX_GUEST_API_PORT": "8006",
        }
        self.env = {
            **self.guest_settings,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "PROXMOX_LAUNCHER_SHARE": str(self.share),
            "PROXMOX_ISO_URL": "https://iso.example.org/installer.iso",
            "PROXMOX_GUEST_DISK": "64G",
            "STUB_LOG": str(self.log),
            "STUB_DOWNLOAD": str(root / "installer.iso"),
            "STUB_DISK_BYTES": str(4 * 1024**3),
            "STUB_QEMU_STATUS": "0",
            "STUB_UP": "",
            "STUB_ASKED": "",
        }

    def pin(self, digest: str) -> None:
        (self.share / "iso.sha256").write_text(f"{digest}\n")

    def launch(self, command: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(SCRIPT), command],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def succeed(self, command: str) -> None:
        done = self.launch(command)
        self.assertEqual(done.returncode, 0, done.stderr)

    def text(self, name: str) -> str:
        return (self.guest / name).read_text()  # nocheck: cache-read tempdir

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir


class TestGuestDisk(_Launcher):
    def values(self) -> dict[str, str]:
        lines = self.text(FIRST_BOOT_VALUES).splitlines()
        return dict(line.split("=", 1) for line in lines)

    def test_the_first_start_boots_an_overlay_of_the_installed_disk(self) -> None:
        self.succeed("run")
        installed = list(self.base.iterdir())
        self.assertEqual(len(installed), 1, installed)
        self.assertEqual(self.text(OVERLAY), f"guest on {installed[0]}\n")
        machine = self.calls()[-1]
        self.assertIn(f"file={self.guest / OVERLAY},", machine)
        self.assertIn(f"file={self.guest / FIRST_BOOT_VALUES}", machine)

    def test_the_guest_receives_the_keys_the_guest_channel_expects(self) -> None:
        self.succeed("run")
        values = self.values()
        self.assertEqual(values["FQDN"], FQDN)
        self.assertEqual(
            values["AUTHORIZED_KEY"], self.text("ssh/id_ed25519.pub").strip()
        )
        host_key = base64.b64decode(values["HOST_KEY"]).decode()
        number = host_key.removeprefix("private ").strip()
        self.assertEqual(
            self.text("ssh/known_hosts"), f"pve-guest ssh-ed25519 public-{number}\n"
        )

    def test_a_restart_from_a_newer_image_keeps_the_guest_and_its_keys(self) -> None:
        self.succeed("run")
        (self.guest / OVERLAY).write_text("a node with VMs on it\n")
        before = {name: self.text(name) for name in KEPT}
        self.pin("0" * 64)
        self.log.write_text("")
        self.succeed("run")
        self.assertEqual({name: self.text(name) for name in KEPT}, before)
        self.assertEqual(
            [call.split()[0] for call in self.calls()], ["qemu-system-x86_64"]
        )

    def test_a_name_for_another_node_is_refused_before_a_guest_exists(self) -> None:
        done = self.launch("run", PROXMOX_GUEST_FQDN="pve2.example.org")
        self.assertNotEqual(done.returncode, 0, self.calls())
        self.assertIn("pve2.example.org", done.stderr)
        self.assertEqual(list(self.guest.iterdir()), [])

    def test_a_setting_that_arrived_empty_is_named_before_a_guest_exists(
        self,
    ) -> None:
        for name in self.guest_settings:
            with self.subTest(name=name):
                done = self.launch("run", **{name: ""})
                self.assertNotEqual(done.returncode, 0, self.calls())
                self.assertIn(name, done.stderr)
                self.assertEqual(list(self.guest.iterdir()), [])

    def test_an_installer_that_wrote_no_system_leaves_no_base_disk(self) -> None:
        done = self.launch("build", STUB_DISK_BYTES="196608")
        self.assertNotEqual(done.returncode, 0, "an empty disk became the base disk")
        self.assertIn("before it wrote Proxmox VE", done.stderr)
        self.assertEqual(list(self.base.glob("base-*")), [])

    def test_an_installed_base_disk_is_not_installed_again(self) -> None:
        self.succeed("build")
        self.log.write_text("")
        self.succeed("build")
        self.assertEqual(self.calls(), [])


class TestEndOfTheGuest(_Launcher):
    def setUp(self) -> None:
        super().setUp()
        (self.guest / OVERLAY).write_text("a node with VMs on it\n")
        self.fifos = {}
        for name in ("STUB_UP", "STUB_ASKED", "STUB_OFF"):
            path = self.log.with_name(name)
            os.mkfifo(path)
            self.fifos[name] = os.open(path, os.O_RDWR)
            self.addCleanup(os.close, self.fifos[name])
            self.env[name] = str(path)

    def heard(self, name: str) -> str:
        """
        Args:
            name: FIFO to read from.

        Returns:
            What a stub wrote to it, "" when nothing arrives within five seconds.
        """
        ready, _, _ = select.select([self.fifos[name]], [], [], 5)
        return os.read(self.fifos[name], 100).decode().strip() if ready else ""

    def running(self, **env: str) -> subprocess.Popen:
        """
        Args:
            env: replaces variables of the stubs.

        Returns:
            The launcher with its machine up.
        """
        launcher = subprocess.Popen(
            ["sh", str(SCRIPT)],
            env={**self.env, **env},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.addCleanup(launcher.wait)
        self.addCleanup(self.kill, launcher.pid)
        self.assertEqual(self.heard("STUB_UP"), "running")
        return launcher

    def kill(self, group: int) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(group, signal.SIGKILL)

    def ends(self, launcher: subprocess.Popen, seconds: float) -> bool:
        with contextlib.suppress(subprocess.TimeoutExpired):
            launcher.wait(timeout=seconds)
        return launcher.returncode is not None

    def test_a_machine_that_breaks_off_ends_the_container_with_its_status(
        self,
    ) -> None:
        done = self.launch("run", STUB_UP="", STUB_QEMU_STATUS="3")
        self.assertEqual(done.returncode, 3, done.stderr)

    def test_a_stop_shuts_the_guest_down_and_waits_until_it_is_off(self) -> None:
        launcher = self.running()
        launcher.terminate()
        self.assertEqual(self.heard("STUB_ASKED"), "poweroff")
        self.assertFalse(
            self.ends(launcher, 0.3), "the container ended under a running guest"
        )
        os.write(self.fifos["STUB_OFF"], b"\n")
        self.assertTrue(self.ends(launcher, 5), "the container outlives its guest")
        self.assertEqual(self.calls()[-1], "the guest went down by itself")

    def test_a_stop_ends_a_guest_that_does_not_answer(self) -> None:
        launcher = self.running(STUB_ASKED="")
        launcher.terminate()
        self.assertTrue(self.ends(launcher, 5), "the container waits for ever")
        self.assertNotEqual(self.calls()[-1], "the guest went down by itself")


if __name__ == "__main__":
    unittest.main()
