from __future__ import annotations

import importlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.lint.repository import dockerfile_instructions

gates = importlib.import_module(
    "tests.unit.python.roles.svc-ai-models.test_engine_gates"
)

ARGV_STUB = Path(__file__).parent / "fixtures" / "argv.sh"
PROGRAM_ENGINES = {
    role: spec for role, spec in gates.ENGINES.items() if "program" in spec
}


def command_argv(dockerfile: str, program: str, env: dict[str, str]) -> list[str]:
    """Args:
        dockerfile: text of the Dockerfile.
        program: the binary the CMD execs.
        env: the container environment.

    Returns:
        The arguments the CMD hands to the program.
    """
    (command,) = [
        json.loads(arguments)
        for keyword, arguments in dockerfile_instructions(dockerfile)
        if keyword == "CMD"
    ]
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir, log = Path(tmp) / "bin", Path(tmp) / "argv"
        bin_dir.mkdir()
        (bin_dir / program).symlink_to(ARGV_STUB)
        subprocess.run(
            command,
            env={
                **env,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
            },
            capture_output=True,
            text=True,
            check=True,
        )
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return written.splitlines()


class TestEngineGates(unittest.TestCase):
    def test_every_engine_reads_the_store_offline_behind_its_manifest_gate(
        self,
    ) -> None:
        self.assertTrue(PROGRAM_ENGINES)
        for role, spec in PROGRAM_ENGINES.items():
            with self.subTest(role=role):
                self.assertEqual(
                    gates.engine_findings(
                        role, spec, gates.sources(role), command_argv
                    ),
                    [],
                )

    def test_the_guard_reports_an_ungated_switch_and_a_writable_mount(self) -> None:
        for role, spec in PROGRAM_ENGINES.items():
            with self.subTest(role=role):
                texts = gates.sources(role)
                texts["env"] = "TRANSFORMERS_OFFLINE=1\n" + texts["env"]
                texts["vars"] = texts["vars"].replace(":ro']", "']")
                self.assertEqual(
                    {
                        "unstored: the offline switches are ['TRANSFORMERS_OFFLINE']",
                        f"stored: the store mount is ['{gates.STORE}:{gates.STORE}']",
                    }
                    - set(gates.engine_findings(role, spec, texts, command_argv)),
                    set(),
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
