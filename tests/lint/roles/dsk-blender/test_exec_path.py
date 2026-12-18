from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module("tests.unit.python.roles.dsk-blender.test_exec_path")
_system_exec_path = _unit._system_exec_path

ROOT_OWNED = ("/usr/", "/sbin", "/bin")


class TestBlenderExecPath(unittest.TestCase):
    def test_the_include_path_holds_only_root_owned_dirs(self):  # nocheck: test.text-presence -- parses EXEC_PATH_SYSTEM from group_vars YAML and checks every segment's owner prefix  # fmt: skip
        segments = str(_system_exec_path()).split(":")
        self.assertTrue(
            all(segment.startswith(ROOT_OWNED) for segment in segments),
            f"{segments}: the include PATH also reaches the package_install of "
            f"pipx, which runs as root, so a dir the workstation user can write "
            f"would let that user plant a binary root executes",
        )


if __name__ == "__main__":
    unittest.main()
