from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

RUN_SCRIPT = PROJECT_ROOT / "scripts" / "tests" / "code" / "run.sh"
LEDGER_LIB = PROJECT_ROOT / "scripts" / "tests" / "ledger" / "lib.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PYTHON_STUB = FIXTURES / "run" / "python.sh"
NO_OP = FIXTURES / "run" / "noop.sh"
UNSET = "<unset>"


def _executable(path: Path, fixture: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(fixture)


def _printed(output: str) -> dict[str, str]:
    keys = ("PYTHONPYCACHEPREFIX", "PYTHONDONTWRITEBYTECODE")
    return {
        key: value
        for key, _, value in (line.partition("=") for line in output.splitlines())
        if key in keys
    }


class TestRunBytecode(unittest.TestCase):
    def setUp(self) -> None:
        checkout = tempfile.TemporaryDirectory()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(checkout.cleanup)
        self.addCleanup(scratch.cleanup)
        self.root = Path(checkout.name).resolve()
        self.scratch = Path(scratch.name).resolve()
        code = self.root / "scripts" / "tests" / "code"
        code.mkdir(parents=True)
        shutil.copy(RUN_SCRIPT, code / "run.sh")
        (self.root / "scripts" / "tests" / "ledger").mkdir()
        shutil.copy(LEDGER_LIB, self.root / "scripts" / "tests" / "ledger" / "lib.sh")
        loader = self.root / "scripts" / "meta" / "env" / "load.sh"
        loader.parent.mkdir(parents=True)
        loader.write_text(":\n")
        _executable(self.root / "scripts" / "install" / "dev-extras.sh", NO_OP)
        _executable(self.root / "bin" / "make", NO_OP)
        _executable(self.root / "bin" / "python", PYTHON_STUB)
        self.prefix = self.root / "build" / f"pycache-{os.getuid()}" / "unit"

    def _run(self, on_github: str, tmpdir: Path) -> dict[str, str]:
        return _printed(self._output(on_github, tmpdir, "false"))

    def _pytest_argv(self, on_github: str, ledger: str, **extra: str) -> str:
        lines = self._output(on_github, self.scratch, ledger, **extra).splitlines()
        return next(
            line.partition("=")[2]
            for line in lines
            if line.startswith("ARGV=") and " pytest " in line
        )

    def _output(self, on_github: str, tmpdir: Path, ledger: str, **extra: str) -> str:
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("INFINITO_", "PYTHON", "PARALLEL_"))
            and key not in ("BASH_ENV", "PWD", "TMPDIR", "test_paths", "test_share")
        } | {
            "INFINITO_RUNNING_ON_ACT": "false",
            "INFINITO_RUNNING_ON_GITHUB": on_github,
            "INFINITO_TEST_LEDGER": ledger,
            "INFINITO_TEST_LEDGER_DIR": str(self.scratch),
            "INFINITO_TEST_PATTERN": "test*.py",
            "INFINITO_TEST_TYPE": "unit",  # nocheck: makefile-supplied
            "INFINITO_WORKER_CPU": "1",
            "PYTHON": str(self.root / "bin" / "python"),
            "STUB_PYTHON": sys.executable,
            "TMPDIR": str(tmpdir),
            **extra,
        }
        proc = subprocess.run(
            ["bash", str(self.root / "scripts" / "tests" / "code" / "run.sh")],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def _cached(self, source_dir: Path) -> Path:
        pyc = self.prefix / source_dir.relative_to("/") / "mod.cpython-314.pyc"
        pyc.parent.mkdir(parents=True)
        pyc.write_text("")
        return pyc

    def test_a_local_run_writes_bytecode_below_build_per_suite(self) -> None:
        self.assertEqual(
            self._run("false", self.scratch),
            {"PYTHONPYCACHEPREFIX": str(self.prefix), "PYTHONDONTWRITEBYTECODE": UNSET},
        )

    def test_a_local_run_drops_scratch_bytecode_and_keeps_the_checkouts(self) -> None:
        stale = self._cached(self.scratch / "tmpabc")
        kept = self._cached(self.root / "utils")

        self._run("false", self.scratch)

        self.assertFalse(stale.exists())
        self.assertFalse((self.prefix / self.scratch.relative_to("/")).exists())
        self.assertTrue(kept.exists())

    def test_a_checkout_below_the_scratch_root_keeps_its_bytecode(self) -> None:
        kept = self._cached(self.root / "utils")

        self._run("false", self.root.parent)

        self.assertTrue(kept.exists())

    def test_a_github_run_writes_no_bytecode(self) -> None:
        stale = self._cached(self.scratch / "tmpabc")

        self.assertEqual(
            self._run("true", self.scratch),
            {"PYTHONPYCACHEPREFIX": UNSET, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertTrue(stale.exists())

    def test_a_local_run_with_the_ledger_runs_only_the_selected_files(self) -> None:
        argv = self._pytest_argv("false", "true")
        self.assertIn(" pytest tests/unit/test_picked.py -q ", argv)

    def test_the_ledger_off_runs_the_suite_directory(self) -> None:
        argv = self._pytest_argv("false", "false")
        self.assertIn(" pytest tests/unit -q ", argv)

    def test_only_a_machine_with_a_share_hands_it_to_pytest(self) -> None:
        self.assertIn(
            " --share=2/3 ", self._pytest_argv("true", "false", test_share="2/3")
        )
        self.assertNotIn("--share", self._pytest_argv("true", "false"))

    def test_a_github_run_ignores_the_ledger(self) -> None:
        argv = self._pytest_argv("true", "true")
        self.assertIn(" pytest tests/unit -q ", argv)


if __name__ == "__main__":
    unittest.main()
