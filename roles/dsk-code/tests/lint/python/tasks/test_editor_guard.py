import importlib
import unittest

_unit = importlib.import_module(
    "roles.dsk-code.tests.unit.python.tasks.test_editor_guard"
)
VARS = _unit.VARS
unit = _unit.unit


class CodeOssProtectionTest(unittest.TestCase):
    def test_service_runs_the_installed_script_on_the_live_roots(self):
        self.assertEqual(
            unit("protect-code-oss.service")["Service"]["ExecStart"].split()[0],
            VARS["code_protect_script"],
        )


if __name__ == "__main__":
    unittest.main()
