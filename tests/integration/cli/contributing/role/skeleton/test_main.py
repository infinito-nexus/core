from __future__ import annotations

import subprocess
import sys
import unittest

from utils.cache import PROJECT_ROOT

ALLOWED_THIRD_PARTY = {"cli", "utils", "jinja2", "markupsafe", "yaml", "_yaml"}
SITE_HOOKS = {"sitecustomize", "usercustomize"}
SITE_HOOK_PREFIXES = ("_", "sphinxcontrib", "cython")


class TestDependencies(unittest.TestCase):
    def test_the_renderer_imports_only_the_standard_library_jinja2_and_pyyaml(self):
        probe = (
            "import sys, cli.contributing.role.skeleton.__main__; "
            "print(' '.join(sorted({name.split('.')[0] for name in sys.modules})))"
        )
        loaded = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        foreign = {
            name
            for name in loaded
            if name not in sys.stdlib_module_names
            and name not in ALLOWED_THIRD_PARTY
            and name not in SITE_HOOKS
            and not name.startswith(SITE_HOOK_PREFIXES)
        }
        self.assertEqual(set(), foreign)


if __name__ == "__main__":
    unittest.main()
