"""Pytest plugin that lets the processes of one run share their parsed YAML."""

from __future__ import annotations

import os
import tempfile
from typing import TYPE_CHECKING

from utils.cache.parsed import FOLDER

if TYPE_CHECKING:
    from _pytest.config import Config


def pytest_configure(config: Config) -> None:
    if hasattr(config, "workerinput"):
        return
    folder = tempfile.TemporaryDirectory(prefix="parsed-yaml-")
    os.environ[FOLDER] = folder.name
    config.add_cleanup(folder.cleanup)
    config.add_cleanup(lambda: os.environ.pop(FOLDER, None))
