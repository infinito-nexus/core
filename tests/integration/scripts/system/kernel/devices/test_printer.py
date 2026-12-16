from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from utils.roles.devices import main, required_devices
from utils.roles.mapping import ROLE_FILE_META_SERVICES

VIRT_ROLE = "svc-virt-alpha"
VIRT_DEVICES = ["/dev/kvm", "/dev/vhost-vsock"]
PLAIN_ROLE = "svc-virt-gamma"
SHARING_ROLE = "svc-virt-beta"


def _role(roles_dir: Path, role: str, body: str) -> None:
    """Args:
    roles_dir: the fixture ``roles`` directory.
    role: the role to create.
    body: its ``meta/services.yml``.
    """
    (roles_dir / role / "meta").mkdir(parents=True)
    (roles_dir / role / ROLE_FILE_META_SERVICES).write_text(body, encoding="utf-8")


class TestRequiredDevices(unittest.TestCase):
    def test_every_device_names_every_role_of_the_round_that_needs_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp)
            _role(
                roles_dir, "svc-virt-alpha", "alpha:\n  requires_devices: [/dev/kvm]\n"
            )
            _role(
                roles_dir,
                "svc-virt-beta",
                "beta:\n  requires_devices: [/dev/net/tun, /dev/kvm]\n",
            )
            _role(roles_dir, "svc-virt-gamma", "gamma:\n  lifecycle: alpha\n")
            needs = required_devices(
                roles_dir, ["svc-virt-alpha", "svc-virt-gamma", "svc-virt-beta"]
            )

        self.assertEqual(
            needs,
            {
                "/dev/kvm": ["svc-virt-alpha", "svc-virt-beta"],
                "/dev/net/tun": ["svc-virt-beta"],
            },
        )

    def test_a_round_of_roles_without_a_declaration_needs_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(required_devices(Path(tmp), ["web-app-absent"]), {})


class TestPrinter(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles_dir = Path(tmp.name)
        devices = ", ".join(VIRT_DEVICES)
        _role(self.roles_dir, VIRT_ROLE, f"alpha:\n  requires_devices: [{devices}]\n")
        _role(self.roles_dir, PLAIN_ROLE, "gamma:\n  lifecycle: alpha\n")
        _role(self.roles_dir, SHARING_ROLE, "beta:\n  requires_devices: [/dev/kvm]\n")

    def _run(self, *role_ids: str) -> tuple[int, list[str], str]:
        """Args:
            role_ids: the role ids handed to the printer.

        Returns:
            Its exit code, the device paths it printed and its stderr.
        """
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main([str(self.roles_dir), *role_ids])
        return rc, out.getvalue().splitlines(), err.getvalue()

    def test_a_role_prints_the_devices_it_declares(self) -> None:
        rc, devices, _ = self._run(VIRT_ROLE)
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(devices), VIRT_DEVICES)

    def test_a_relative_roles_directory_reads_the_same_roles(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([os.path.relpath(self.roles_dir), VIRT_ROLE])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().splitlines(), self._run(VIRT_ROLE)[1])

    def test_a_role_without_devices_prints_nothing(self) -> None:
        self.assertEqual(self._run(PLAIN_ROLE)[:2], (0, []))

    def test_a_device_two_roles_need_is_printed_once(self) -> None:
        rc, devices, _ = self._run(VIRT_ROLE, PLAIN_ROLE, SHARING_ROLE)
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(devices), VIRT_DEVICES)

    def test_an_unknown_role_fails_naming_it(self) -> None:
        rc, devices, err = self._run(VIRT_ROLE, "svc-virt-nowhere")
        self.assertEqual(rc, 2)
        self.assertEqual(devices, [])
        self.assertIn("svc-virt-nowhere", err)

    def test_no_role_fails(self) -> None:
        self.assertEqual(self._run()[0], 2)


if __name__ == "__main__":
    unittest.main()
