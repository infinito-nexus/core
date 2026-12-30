"""Pytest plugin that lets the plays of one run share their compiled modules."""

from __future__ import annotations

import os
import tempfile
from typing import TYPE_CHECKING

from utils.cache import PROJECT_ROOT

if TYPE_CHECKING:
    from _pytest.config import Config

FOLDER = "MODULE_CODE_FOLDER"
STARTUP = PROJECT_ROOT / "utils" / "tests" / "startup"


def pytest_configure(config: Config) -> None:
    if hasattr(config, "workerinput"):
        return
    folder = tempfile.TemporaryDirectory(prefix="module-code-")
    before = {key: os.environ.get(key) for key in (FOLDER, "PYTHONPATH")}
    os.environ[FOLDER] = folder.name
    os.environ["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(STARTUP), before["PYTHONPATH"]))
    )

    def restore() -> None:
        folder.cleanup()
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    config.add_cleanup(restore)
