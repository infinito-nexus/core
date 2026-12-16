from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout

from cli.administration.deploy.development.deploy.required import main
from utils import PROJECT_ROOT

ROLES = str(PROJECT_ROOT / "roles")


def _run(*role_ids: str) -> tuple[int, list[str], str]:
    """Args:
        role_ids: the role ids handed to the printer.

    Returns:
        Its exit code, the device paths it printed and its stderr.
    """
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main([ROLES, *role_ids])
    return rc, out.getvalue().splitlines(), err.getvalue()


class TestRequired(unittest.TestCase):
    def test_incus_prints_the_devices_its_virtual_machines_need(self) -> None:
        rc, devices, _ = _run("svc-virt-incus")
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(devices), ["/dev/kvm", "/dev/vhost-vsock"])

    def test_a_relative_roles_directory_reads_the_same_roles(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([os.path.relpath(ROLES), "svc-virt-incus"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().splitlines(), _run("svc-virt-incus")[1])

    def test_a_role_without_devices_prints_nothing(self) -> None:
        self.assertEqual(_run("web-app-gitea")[:2], (0, []))

    def test_a_device_two_roles_need_is_printed_once(self) -> None:
        rc, devices, _ = _run("svc-virt-incus", "web-app-gitea", "svc-virt-incus")
        self.assertEqual(rc, 0)
        self.assertEqual(len(devices), len(set(devices)))

    def test_an_unknown_role_fails_naming_it(self) -> None:
        rc, devices, err = _run("svc-virt-incus", "svc-virt-nowhere")
        self.assertEqual(rc, 2)
        self.assertEqual(devices, [])
        self.assertIn("svc-virt-nowhere", err)

    def test_no_role_fails(self) -> None:
        self.assertEqual(_run()[0], 2)


if __name__ == "__main__":
    unittest.main()
