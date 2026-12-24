from __future__ import annotations

import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

_unit = importlib.import_module(
    "roles.web-app-wordpress.tests.unit.python.test_core_pin"
)
_tasks = _unit._tasks


class TestTheCoreWait(unittest.TestCase):
    def setUp(self):
        self.task = _tasks("utils/core/wait.yml")[0]
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _waited(self, stub: str, probes: int) -> int:
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in (("container", stub), ("sleep", "exit 0")):
            script = bin_dir / name
            script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            script.chmod(0o755)
        templar = Templar(
            loader=DataLoader(),
            variables={
                "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
                "WORDPRESS_DOCKER_HTML_PATH": str(self.root / "html"),
            },
        )
        command = templar.template(
            trust_as_template(self.task["ansible.builtin.shell"])
        )
        result = subprocess.run(
            ["sh", "-c", command.replace("$(seq 60)", f"$(seq {probes})")],
            env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
            capture_output=True,
            check=False,
        )
        return result.returncode

    def test_core_that_appears_within_the_window_ends_the_wait(self):
        stub = '[ -f "$5" ] || { mkdir -p "$(dirname "$5")"; touch "$5"; exit 1; }'
        self.assertEqual(self._waited(stub, 3), 0)

    def test_core_that_never_appears_leaves_a_nonzero_rc(self):
        self.assertNotEqual(self._waited("exit 1", 3), 0)


if __name__ == "__main__":
    unittest.main()
