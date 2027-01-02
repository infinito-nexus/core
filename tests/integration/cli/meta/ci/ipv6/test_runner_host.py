from __future__ import annotations

import subprocess
import sys
import unittest

from utils.cache.files import PROJECT_ROOT

PACKAGE = PROJECT_ROOT / "cli" / "meta" / "ci" / "ipv6"
IMPORT_WITHOUT_ANSIBLE = (
    "import importlib, sys\n"
    "class Block:\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        if name == 'ansible' or name.startswith('ansible.'):\n"
    "            raise ImportError(f'blocked: {name}')\n"
    "sys.meta_path.insert(0, Block())\n"
    "importlib.import_module(sys.argv[1])\n"
)


class TestRunnerHostPython(unittest.TestCase):
    def test_every_check_imports_without_ansible(self) -> None:
        checks = sorted(path.parent.name for path in PACKAGE.glob("*/__main__.py"))
        self.assertTrue(checks)
        for check in checks:
            with self.subTest(check=check):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        IMPORT_WITHOUT_ANSIBLE,
                        f"cli.meta.ci.ipv6.{check}.__main__",
                    ],
                    cwd=PROJECT_ROOT,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
