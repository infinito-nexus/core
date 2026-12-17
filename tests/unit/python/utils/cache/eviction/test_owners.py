# covers: utils/cache/eviction/owners.py
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.cache.eviction import owners

RUNNER = "infinito-infra-runner"
CACHE = Path("/var/cache/infinito/core/cache")
MOUNTS = json.dumps(
    [
        {"Type": "bind", "RW": True, "Source": str(CACHE), "Destination": str(CACHE)},
        {"Type": "bind", "RW": True, "Source": "/host", "Destination": "/inner"},
    ]
)


class TestRemoveInRunner(unittest.TestCase):
    def _remove(self, mounts: str | None, paths: list[Path]) -> list[tuple]:
        with (
            patch.object(owners, "run_command", return_value=mounts),
            patch.object(owners.subprocess, "run") as run,
        ):
            owners.remove_in_runner(RUNNER, 65534, 65534, paths)
        return run.call_args_list

    def test_only_paths_below_an_identical_bind_reach_rm(self) -> None:
        inside = CACHE / "pip" / "c"
        calls = self._remove(MOUNTS, [inside, Path("/inner/x"), Path("/etc/passwd")])
        self.assertEqual(len(calls), 1)
        argv = calls[0].args[0]
        self.assertEqual(argv[argv.index("--user") + 1], "65534:65534")
        self.assertEqual(calls[0].kwargs["input"], bytes(inside))

    def test_nothing_runs_when_no_path_lies_below_an_identical_bind(self) -> None:
        self.assertEqual(self._remove(MOUNTS, [Path("/inner/x")]), [])

    def test_nothing_runs_when_the_runner_cannot_be_inspected(self) -> None:
        self.assertEqual(self._remove(None, [CACHE / "pip" / "c"]), [])


if __name__ == "__main__":
    unittest.main()
