from __future__ import annotations

import os
from pathlib import Path

STANDIN = Path(__file__).parent / "fixtures" / "_rsync.py"


def standin_rsync(folder: Path, ends: tuple[int, ...] = ()) -> dict[str, str]:
    """
    Args:
        folder: an existing folder the stand-in may use; its subfolder
            ``hosts`` stands for the file system of every host.
        ends: the exit code of every call in order; a call beyond them ends
            with 0. A call that does not end with 0 is cut off.

    Returns:
        The environment in which ``rsync`` is the stand-in.
    """
    binaries = folder / "rsync-bin"
    binaries.mkdir()
    (binaries / "rsync").symlink_to(STANDIN)
    hosts = folder / "hosts"
    hosts.mkdir()
    plan = folder / "rsync-ends"
    plan.write_text("".join(f"{end}\n" for end in ends))
    return {
        "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
        "STANDIN_RSYNC_ENDS": str(plan),
        "STANDIN_RSYNC_HOSTS": str(hosts),
    }
