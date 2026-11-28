from __future__ import annotations

import fcntl
import subprocess
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import PROJECT_ROOT

PROBE = PROJECT_ROOT / "roles/web-app-friendica/files/shell/probe_install_complete.sh"
INIT_LOCK = "friendica-init-sync.lock"
CONFIG = "config/local.config.php"


def _run_probe(
    *, files: tuple[str, ...], hold_init_lock: bool
) -> subprocess.CompletedProcess:
    """Run the probe against a fake html volume.

    Args:
        files: paths relative to the html volume that exist before the probe runs.
        hold_init_lock: hold the init lock while the probe runs, as an entrypoint
            that is still copying, installing or upgrading does.
    """
    with TemporaryDirectory() as directory:
        app_dir = Path(directory)
        (app_dir / "config").mkdir()
        for relative in files:
            (app_dir / relative).write_text("", encoding="utf-8")
        with ExitStack() as stack:
            if hold_init_lock:
                lock = stack.enter_context(
                    (app_dir / INIT_LOCK).open("w", encoding="utf-8")
                )
                fcntl.flock(lock, fcntl.LOCK_EX)
            return subprocess.run(
                ["sh", str(PROBE), str(app_dir), str(app_dir / CONFIG)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )


class TestProbeInstallComplete(unittest.TestCase):
    def test_waits_while_the_entrypoint_still_installs(self):
        result = _run_probe(files=("VERSION", CONFIG, INIT_LOCK), hold_init_lock=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(INIT_LOCK, result.stderr)

    def test_releases_once_the_entrypoint_freed_the_lock(self):
        result = _run_probe(files=("VERSION", CONFIG, INIT_LOCK), hold_init_lock=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_waits_for_each_artefact_the_entrypoint_has_not_produced(self):
        complete = ("VERSION", CONFIG, INIT_LOCK)
        for missing in complete:
            with self.subTest(missing=missing):
                present = tuple(path for path in complete if path != missing)
                result = _run_probe(files=present, hold_init_lock=False)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(missing, result.stderr)


if __name__ == "__main__":
    unittest.main()
