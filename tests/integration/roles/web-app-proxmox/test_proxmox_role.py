from __future__ import annotations

import importlib
import os
import subprocess
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-proxmox.test_proxmox_role"
)
DOCKERFILE = _unit.DOCKERFILE


class TestImage(unittest.TestCase):
    def test_dockerfile_check_refuses_smuggled_and_unpinned_words(self):
        line = next(
            line for line in DOCKERFILE.splitlines() if "for pin in" in line
        ).strip()
        script = line.removeprefix("&& ").removesuffix(" \\")
        for pins, code in (
            ("a=1.0 b=2.0", 0),
            ("a=1.0 evil-pkg", 1),
            ("a=1.0 b=", 1),
        ):
            result = subprocess.run(
                ["sh", "-c", script],
                env={"PROXMOX_PACKAGES": pins, "PATH": os.environ["PATH"]},
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, code, pins)


if __name__ == "__main__":
    unittest.main()
