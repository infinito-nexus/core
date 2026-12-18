"""Lint: Python packages reach a host only through sys-pip-install and requirements files.

``sys-pip-install`` is the one role that calls the ``pip`` module, and a pinned
package list lives in a ``files/requirements*.txt`` Dependabot tracks, as the
Wazuh agent's Docker listener does, never inline in a task or a var.
"""

from __future__ import annotations

import re
import unittest

from utils.cache import ROLES_DIR
from utils.cache.files import read_text

PIP_MODULE = re.compile(r"^\s*(?:-\s+)?(?:ansible\.builtin\.)?pip:\s*$", re.MULTILINE)
INLINE_PIN = re.compile(r"""^\s*-?\s*["']?[A-Za-z0-9_.\-\[\]]+==\d""", re.MULTILINE)
OWNER = "sys-pip-install"


class TestPipOnlyThroughSysPipInstall(unittest.TestCase):
    def test_no_role_but_sys_pip_install_calls_the_pip_module(self):
        offenders = [
            str(path.relative_to(ROLES_DIR))
            for path in sorted(ROLES_DIR.glob("*/tasks/**/*.yml"))
            if path.relative_to(ROLES_DIR).parts[0] != OWNER
            and PIP_MODULE.search(read_text(str(path)))
        ]
        self.assertEqual(offenders, [], f"install Python packages through {OWNER}")

    def test_no_role_pins_a_pip_package_inline(self):
        offenders = [
            str(path.relative_to(ROLES_DIR))
            for pattern in ("*/tasks/**/*.yml", "*/vars/*.yml", "*/meta/*.yml")
            for path in sorted(ROLES_DIR.glob(pattern))
            if INLINE_PIN.search(read_text(str(path)))
        ]
        self.assertEqual(
            offenders,
            [],
            "pin pip packages in files/requirements*.txt, tracked by Dependabot",
        )


if __name__ == "__main__":
    unittest.main()
