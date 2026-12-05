from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

MAKEFILE = PROJECT_ROOT / "Makefile"
LOADER = Path("scripts") / "meta" / "env" / "load.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PYTHON_STUB = FIXTURES / "make_target" / "python.sh"
MAKE_STUB = FIXTURES / "make_target" / "make.sh"
SCRIPT_STUB = FIXTURES / "make_target" / "script.sh"
SUDO = FIXTURES / "make_target" / "sudo.sh"


def run_target(
    target: str,
    arguments: tuple[str, ...],
    scripts: tuple[str, ...],
    env: dict[str, str],
) -> tuple[subprocess.CompletedProcess, list[str]]:
    """
    Args:
        target: the make target of the repository Makefile, run in an empty
            directory.
        arguments: the make command-line arguments after it.
        scripts: repository-relative scripts its recipe calls; each becomes a
            stub that logs its call under that path.
        env: the variables of the run beside PATH and the stubs; STUB_ENV names
            the variables a script stub logs after its arguments,
            STUB_PYTHON_RC the exit status of the stubbed interpreter.

    Returns:
        The finished make run and every stub call in order; the interpreter
        logs as ``python`` and a recursive make as ``make``.
    """
    real_make = shutil.which("make")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / ".stub-bin"
        log = root / ".stub-calls.log"
        log.touch()
        (root / LOADER).parent.mkdir(parents=True)
        (root / LOADER).write_text("", encoding="utf-8")
        stubs = {
            bin_dir / "python": PYTHON_STUB,
            bin_dir / "python3": PYTHON_STUB,
            bin_dir / "make": MAKE_STUB,
            bin_dir / "sudo": SUDO,
            **{root / script: SCRIPT_STUB for script in scripts},
        }
        for path, fixture in stubs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(fixture)
        done = subprocess.run(
            [
                "make",
                "-e",
                "-s",
                "--no-print-directory",
                "-f",
                str(MAKEFILE),
                "-C",
                str(root),
                target,
                *arguments,
            ],
            executable=real_make,
            env={
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "BASH_ENV": "",
                "PYTHON": str(bin_dir / "python"),
                "STUB_LOG": str(log),
                "STUB_ROOT": str(root),
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done, read_text(str(log)).splitlines()
