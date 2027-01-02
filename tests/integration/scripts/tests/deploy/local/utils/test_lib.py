from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from utils.cache.files import PROJECT_ROOT

LIB = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "local" / "utils" / "lib.sh"


def _inventory_vars(extra: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "INFINITO_INVENTORY_EXTRA_VARS"}
    env["PYTHON"] = sys.executable
    if extra is not None:
        env["INFINITO_INVENTORY_EXTRA_VARS"] = extra
    return subprocess.run(
        ["bash", "-c", 'source "$1"; inventory_vars', "bash", str(LIB)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


class TestInventoryVars(unittest.TestCase):
    def test_extra_vars_are_laid_over_the_base(self) -> None:
        base_run = _inventory_vars(None)
        self.assertEqual(base_run.returncode, 0, base_run.stderr)
        base = json.loads(base_run.stdout)
        overridden = next(iter(base))
        extra = {
            overridden: "override",
            "applications": {"app": {"services": {"svc": {"targets": ["host"]}}}},
        }
        result = _inventory_vars(json.dumps(extra))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {**base, **extra})

    def test_the_log_names_the_extra_vars_without_their_values(self) -> None:
        extra = {"first_var": "value-one", "second_var": {"nested": "value-two"}}
        result = _inventory_vars(json.dumps(extra))
        self.assertEqual(result.returncode, 0, result.stderr)
        for name, value in (("first_var", "value-one"), ("second_var", "value-two")):
            with self.subTest(name=name):
                self.assertIn(name, result.stderr)
                self.assertNotIn(value, result.stderr)

    def test_invalid_extra_vars_fail(self) -> None:
        result = _inventory_vars("{not json")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
