from __future__ import annotations

import subprocess
import sys
import unittest

from utils import PROJECT_ROOT

_TOOLS = ("actionlint", "hadolint", "shfmt")

_BOOTSTRAP_PROBE = """
import sys


class _NoPyYAML:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "yaml" or fullname.startswith("yaml."):
            raise ImportError("PyYAML is absent during the lint bootstrap")
        return None


sys.meta_path.insert(0, _NoPyYAML())

from utils.install.lint import actionlint, hadolint, shfmt

for module, tool in ((actionlint, "actionlint"), (hadolint, "hadolint"), (shfmt, "shfmt")):
    print(tool, *module.resolve_release(tool))
"""


class TestBootstrapNeedsNoPyYAML(unittest.TestCase):
    def test_the_installers_import_and_resolve_without_pyyaml(self) -> None:
        result = subprocess.run(
            [sys.executable, "-c", _BOOTSTRAP_PROBE],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for tool in _TOOLS:
            self.assertIn(tool, result.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
