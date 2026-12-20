from __future__ import annotations

import importlib
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "roles.dsk-blender.tests.unit.python.files.test_user_addons_dir"
)
user_addons_dir = _unit.user_addons_dir
_Host = _unit._Host


class TestDistributionBlender(_Host, unittest.TestCase):
    def test_blender_names_the_directory_itself(self):
        named = "/home/alice/.config/blender/4.3/scripts/addons"
        self.install_native(f"Blender 4.3.2\nADDONS={named}\n\nBlender quit\n")
        self.assertEqual(user_addons_dir.addons_dir("blender", self.home), Path(named))

    def test_blender_runs_in_background_mode(self):
        self.install_native("ADDONS=/home/alice/.config/blender/4.3/scripts/addons\n")
        user_addons_dir.addons_dir("blender", self.home)
        self.assertEqual(len(self.started()), 1)
        self.assertEqual(self.started()[0][1:3], ["--background", "--python-expr"])

    def test_a_failing_blender_is_reported_with_its_stderr(self):
        self.install_native("", stderr="cannot open display", rc=1)
        with self.assertRaisesRegex(
            user_addons_dir.UnresolvedError, "cannot open display"
        ):
            user_addons_dir.addons_dir("blender", self.home)

    def test_output_without_the_marker_is_refused(self):
        self.install_native("Blender 4.3.2\n\nBlender quit\n")
        with self.assertRaises(user_addons_dir.UnresolvedError):
            user_addons_dir.addons_dir("blender", self.home)


if __name__ == "__main__":
    unittest.main()
