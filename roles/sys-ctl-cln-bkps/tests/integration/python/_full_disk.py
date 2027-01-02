from __future__ import annotations

import io
import runpy
import sys
from contextlib import redirect_stdout
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-cln-bkps/files/python/script.py"


def clean(application: Path, marks: Iterable[str]) -> list[str]:
    """
    Args:
        application: the folder of the versions, two levels below the backups.
        marks: the names that mark a finished version.

    Returns:
        The versions a clean-up of a full disk leaves.
    """
    full = ModuleType("psutil")
    full.disk_usage = lambda _: SimpleNamespace(percent=90)
    argv = ["script.py", "--maximum-backup-size-percent", "75"]
    argv += ["--backups-folder-path", str(application.parent.parent)]
    argv += ["--finished-marks", *marks]
    with (
        patch.dict(sys.modules, {"psutil": full}),
        patch.object(sys, "argv", argv),
        redirect_stdout(io.StringIO()),
    ):
        runpy.run_path(str(SCRIPT), run_name="__main__")
    return sorted(path.name for path in application.iterdir())
