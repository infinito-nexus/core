from __future__ import annotations

import importlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

_unit = importlib.import_module(
    "tests.unit.python.roles.sys-svc-compose.test_egress_scope_gate"
)


def _compose_runs() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(
        ["docker", "compose", "version"], capture_output=True, check=False
    )
    return probe.returncode == 0


class TestWriteGate(unittest.TestCase):
    def test_a_differing_render_is_refused_by_the_validation(self) -> None:
        validate = _unit._evaluate(
            _unit._final_writes()[-1]["stack_host_template"]["validate"],
            _unit._write_variables(_unit.SCOPED),
        )
        with tempfile.TemporaryDirectory() as tmp:
            vetted, same, other = (Path(tmp) / name for name in ("v", "s", "o"))
            vetted.write_text("services: {}\n")
            same.write_text("services: {}\n")
            other.write_text("services: {app: {network_mode: host}}\n")
            command = [*shlex.split(validate)[:3], str(vetted)]
            for candidate, code in ((same, 0), (other, 1)):
                with self.subTest(candidate=candidate.name):
                    argv = [part.replace("%s", str(candidate)) for part in command]
                    self.assertEqual(code, subprocess.run(argv, check=False).returncode)


class TestRenderedEnvFile(unittest.TestCase):
    @unittest.skipUnless(_compose_runs(), "needs the docker compose CLI")
    def test_a_host_env_file_is_refused_through_the_wrapper(self) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / _unit.RENDERED))
        task_env = next(task for task in tasks if "environment" in task)["environment"]
        for env_file, refused in (([], False), (["/etc/shadow"], True)):
            with (
                self.subTest(env_file=env_file),
                tempfile.TemporaryDirectory() as root,
            ):
                cmd = _unit._wrapper_cmd(_unit._compose_instance(root, env_file))
                rendered = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    check=True,
                    env={**os.environ, **task_env},
                )
                self.assertEqual(
                    refused, _unit._rendered_refused(json.loads(rendered.stdout))
                )


if __name__ == "__main__":
    unittest.main()
