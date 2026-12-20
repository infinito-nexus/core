# covers: roles/sys-svc-compose/** tests/unit/*/roles/sys-svc-compose/**
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str

from .test_compose import load_script_module

_USB_SYSFS = "/sys/devices/platform/scb/fd500000.pcie/usb1/1-1/1-1:1.0/video4linux"
_CODEC_SYSFS = "/sys/devices/platform/soc/bcm2835-codec/video4linux"
_HOTPLUG_COMPOSE = (
    "services:\n"
    "  hermes:\n"
    "    image: hermes\n"
    "    x-infinito-hotplug:\n"
    '      - {glob: "/dev/video*", major: 81, bus: usb}\n'
    "  db:\n"
    "    image: db\n"
)


class TestDeviceOverride(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = load_script_module()

    def setUp(self):
        env = patch.dict(os.environ, {"INFINITO_CACHE_PACKAGE_FRONTEND_IP": ""})
        env.start()
        self.addCleanup(env.stop)

    def _override(self, nodes: dict) -> dict | None:
        """Args:
            nodes: device path -> (file type bits, major, minor, sysfs dir).

        Returns:
            The services of the written override, None when none was written.
        """
        s = self.script
        real_lstat = os.lstat
        sysfs = {
            f"/sys/dev/char/{major}:{minor}": f"{parent}/video{minor}"
            for _kind, major, minor, parent in nodes.values()
        }

        def fake_lstat(path, *args, **kwargs):
            if path not in nodes:
                return real_lstat(path, *args, **kwargs)
            kind, major, minor, _parent = nodes[path]
            return SimpleNamespace(
                st_mode=kind | 0o660, st_rdev=os.makedev(major, minor)
            )

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            base = proj / "compose.yml"
            base.write_text(_HOTPLUG_COMPOSE, encoding="utf-8")
            with (
                patch.object(s.glob, "glob", return_value=sorted(nodes, reverse=True)),
                patch.object(s.os, "lstat", side_effect=fake_lstat),
                patch.object(s.os.path, "realpath", side_effect=sysfs.get),
            ):
                out = s.generate_device_override(proj, base)
            if out is None:
                return None
            self.assertEqual(out, proj / "compose.devices.override.yml")
            return load_yaml_str(read_text(str(out)))["services"]

    def test_present_usb_cameras_are_granted_sorted(self):
        services = self._override(
            {
                "/dev/video2": (stat.S_IFCHR, 81, 2, _USB_SYSFS),
                "/dev/video0": (stat.S_IFCHR, 81, 0, _USB_SYSFS),
            }
        )
        self.assertEqual(
            services, {"hermes": {"devices": ["/dev/video0", "/dev/video2"]}}
        )

    def test_an_absent_camera_leaves_an_empty_grant(self):
        self.assertEqual(self._override({}), {"hermes": {"devices": []}})

    def test_a_node_of_another_major_is_refused(self):
        services = self._override(
            {
                "/dev/video0": (stat.S_IFCHR, 81, 0, _USB_SYSFS),
                "/dev/video1": (stat.S_IFCHR, 89, 1, _USB_SYSFS),
            }
        )
        self.assertEqual(services["hermes"]["devices"], ["/dev/video0"])

    def test_a_symlink_and_a_regular_file_are_refused(self):
        services = self._override(
            {
                "/dev/video0": (stat.S_IFCHR, 81, 0, _USB_SYSFS),
                "/dev/video1": (stat.S_IFLNK, 81, 1, _USB_SYSFS),
                "/dev/video3": (stat.S_IFREG, 81, 3, _USB_SYSFS),
            }
        )
        self.assertEqual(services["hermes"]["devices"], ["/dev/video0"])

    def test_a_node_off_the_usb_bus_is_refused(self):
        services = self._override(
            {
                "/dev/video0": (stat.S_IFCHR, 81, 0, _USB_SYSFS),
                "/dev/video10": (stat.S_IFCHR, 81, 10, _CODEC_SYSFS),
            }
        )
        self.assertEqual(services["hermes"]["devices"], ["/dev/video0"])

    def test_a_stale_override_is_removed_and_kept_out_of_the_stack(self):
        s = self.script
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "compose.yml").write_text(_HOTPLUG_COMPOSE, encoding="utf-8")
            with patch.object(s.glob, "glob", return_value=[]):
                files = s.detect_compose_files(proj)
            override = proj / "compose.devices.override.yml"
            self.assertEqual(files[-1], override)
            self.assertTrue(override.is_file())

            (proj / "compose.yml").write_text(
                "services:\n  db:\n    image: db\n", encoding="utf-8"
            )
            files = s.detect_compose_files(proj)
            self.assertNotIn(override, files)
            self.assertFalse(override.exists())


if __name__ == "__main__":
    unittest.main()
