from __future__ import annotations

import importlib
import subprocess
import unittest
from pathlib import Path

from utils.cache.host_sync import shared_folder

from . import PROJECT_ROOT

_unit = importlib.import_module("tests.unit.python.utils.cache.test_host_sync")

HostCase = _unit.HostCase
PACMAN = _unit.PACMAN
PACMAN_CONF = _unit.PACMAN_CONF
PACMAN_DEFAULT_CACHE = _unit.PACMAN_DEFAULT_CACHE
SHARED = _unit.SHARED
_cache_dirs = _unit._cache_dirs
_host = _unit._host
_sync = _unit._sync

PACMAN_SH = PROJECT_ROOT / "scripts" / "docker" / "cache" / "pacman.sh"


class TestArchHost(HostCase, unittest.TestCase):
    def test_host_reads_the_folder_the_stack_publishes_into(self) -> None:
        _host(self.root, "arch", {PACMAN_CONF: PACMAN})
        _sync(self.root)
        stack = self.root / "stack"
        _host(stack, "arch", {PACMAN_CONF: PACMAN})
        subprocess.run(
            [
                "bash",
                str(PACMAN_SH),
                str(stack / PACMAN_CONF),
                str(stack / "shared"),
                "",
            ],
            check=True,
            capture_output=True,
        )
        published = _cache_dirs(self.read(Path("stack") / PACMAN_CONF))[-1]
        self.assertEqual(published, shared_folder(str(stack / "shared")))
        self.assertEqual(
            _cache_dirs(self.read(PACMAN_CONF)),
            [PACMAN_DEFAULT_CACHE, shared_folder(SHARED)],
        )


if __name__ == "__main__":
    unittest.main()
