from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "raise_sysctl_floors"
Outcome = tuple[subprocess.CompletedProcess, list[str], list[str]]


def run_with_sysctl(
    script: Path, argument: Path | str, current: dict[str, str]
) -> Outcome:
    """Args:
        script: the script under test.
        argument: its file argument, or the text of a file to hand it.
        current: what ``sysctl -n`` reports per key.

    Returns:
        The finished process, every sudo call and every sysctl write.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        stub_bin = root / "privileged"
        stub_bin.mkdir()
        for path, fixture in (
            (bin_dir / "sudo", FIXTURES / "sudo.sh"),
            (bin_dir / "sysctl", FIXTURES / "sysctl" / "read.sh"),
            (stub_bin / "sysctl", FIXTURES / "sysctl" / "write.sh"),
        ):
            path.symlink_to(fixture)
        state = root / "state"
        state.write_text("".join(f"{key} {value}\n" for key, value in current.items()))
        if isinstance(argument, str):
            text, argument = argument, root / "argument.yml"
            argument.write_text(text)
        log = root / "sudo.log"
        log.touch()
        writes = root / "writes"
        writes.touch()
        env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STUB_LOG=str(log),
            STUB_BIN=str(stub_bin),
            STUB_STATE=str(state),
            STUB_WRITES=str(writes),
        )
        done = subprocess.run(
            ["bash", str(script), str(argument)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return (
            done,
            log.read_text().splitlines(),  # nocheck: cache-read  stub call log
            writes.read_text().splitlines(),  # nocheck: cache-read  stub write log
        )
