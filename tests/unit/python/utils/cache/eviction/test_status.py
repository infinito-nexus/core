# covers: cli/meta/cache/status/__main__.py tests/unit/python/utils/cache/eviction/_helpers.py utils/cache/evict.py utils/cache/eviction/docker.py
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cli.meta.cache.status import __main__ as status_cli
from utils.cache.evict import CACHES, Usage
from utils.cache.eviction.docker import build_cache_usage

from ._helpers import _file

BOUNDS = {
    "INFINITO_CACHE_REGISTRY_MAX_SIZE": "40g",
    "INFINITO_CACHE_PACKAGE_BLOBSTORE_MAX": "20g",
    "INFINITO_CACHE_SHARED_MAX_SIZE": "10g",
    "INFINITO_TOOLS_MODELS_MAX_SIZE": "30g",
    "INFINITO_BUILD_CACHE_MAX_SIZE": "20g",
    "INFINITO_CACHE_MAX_IDLE_DAYS": "30",
    "INFINITO_CACHE_DISK_FLOOR": "15g",
}
ROW_KEYS = {
    "name",
    "path",
    "used_bytes",
    "cap_bytes",
    "headroom_bytes",
    "cap_variable",
    "atime_fallback",
    "complete",
}


def _env(root: Path) -> dict[str, str]:
    return {
        "INFINITO_CACHE_REGISTRY_HOST_PATH": str(root / "registry"),
        "INFINITO_CACHE_PACKAGE_HOST_PATH": str(root / "package"),
        "INFINITO_CACHE_SHARED_HOST_PATH": str(root / "shared"),
        "INFINITO_TOOLS_MODELS_HOST_PATH": str(root / "models"),
        **BOUNDS,
    }


class TestStatus(unittest.TestCase):
    def test_status_prints_one_object_per_cache_without_any_running_stack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _file(root / "shared" / "pip" / "a.whl", 1)
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                patch.dict(os.environ, _env(root)),
                patch.object(status_cli, "run_command", return_value=None),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                returncode = status_cli.main()
        self.assertEqual(returncode, 0, stderr.getvalue())
        rows = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([row["name"] for row in rows], [spec.name for spec in CACHES])
        for row in rows:
            self.assertEqual(set(row), ROW_KEYS)
        shared = rows[[spec.name for spec in CACHES].index("shared")]
        self.assertEqual(shared["cap_bytes"], 10 * 2**30)
        self.assertEqual(
            shared["headroom_bytes"], shared["cap_bytes"] - shared["used_bytes"]
        )
        self.assertGreater(shared["used_bytes"], 0)
        build = rows[-1]
        self.assertEqual(
            [build["path"], build["used_bytes"], build["complete"]], [None, None, False]
        )
        pin_rows = [
            json.loads(line)
            for line in stderr.getvalue().splitlines()
            if line.startswith("{")
        ]
        self.assertEqual([row["cache"] for row in pin_rows], ["pin"])

    def test_the_build_cache_size_comes_from_docker_system_df(self) -> None:
        line = json.dumps({"Type": "Build Cache", "Size": "28.5GB"})
        usage = build_cache_usage(
            lambda _command: f'{{"Type":"Images","Size":"1GB"}}\n{line}\n'
        )
        self.assertEqual(usage, Usage(used=28_500_000_000, complete=True))


if __name__ == "__main__":
    unittest.main()
