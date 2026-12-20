from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module("roles.dsk-gnt-codex.tests.unit.python.test_exec_path")
_exec_path = _unit._exec_path

ROOT_OWNED = ("/usr/", "/sbin", "/bin")


class TestCodexExecPath(unittest.TestCase):
    def test_the_validation_path_holds_only_root_owned_dirs(self):  # nocheck: test.text-presence -- parses EXEC_PATH_SYSTEM from group_vars YAML and checks every segment's owner prefix  # fmt: skip
        segments = str(_exec_path()).split(":")
        self.assertTrue(
            all(segment.startswith(ROOT_OWNED) for segment in segments),
            f"{segments}: a dir the workstation user can write would let a planted "
            "codex answer the validation in place of the installed client",
        )


if __name__ == "__main__":
    unittest.main()
