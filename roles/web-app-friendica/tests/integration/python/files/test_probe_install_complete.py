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
    *, files: tuple[str, ...], held_lock: int | None
) -> subprocess.CompletedProcess:
    """Args:
    files: paths relative to the fake html volume that exist before the probe runs.
    held_lock: ``fcntl.LOCK_EX`` (an entrypoint still copying, installing or
        upgrading), ``fcntl.LOCK_SH`` (a concurrent probe) or ``None``, held on
        the init lock while the probe runs.
    """
    with TemporaryDirectory() as directory:
        app_dir = Path(directory)
        (app_dir / "config").mkdir()
        for relative in files:
            (app_dir / relative).write_text("", encoding="utf-8")
        with ExitStack() as stack:
            if held_lock is not None:
                lock = stack.enter_context(
                    (app_dir / INIT_LOCK).open("w", encoding="utf-8")
                )
                fcntl.flock(lock, held_lock)
            return subprocess.run(
                ["sh", str(PROBE), str(app_dir), str(app_dir / CONFIG)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )


class TestProbeInstallComplete(unittest.TestCase):
    def test_waits_while_the_entrypoint_still_installs(self):
        result = _run_probe(
            files=("VERSION", CONFIG, INIT_LOCK), held_lock=fcntl.LOCK_EX
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(INIT_LOCK, result.stderr)

    def test_releases_once_the_entrypoint_freed_the_lock(self):
        result = _run_probe(files=("VERSION", CONFIG, INIT_LOCK), held_lock=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_only_reads_the_lock_so_concurrent_probes_never_block(self):
        result = _run_probe(
            files=("VERSION", CONFIG, INIT_LOCK), held_lock=fcntl.LOCK_SH
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_waits_for_each_artefact_the_entrypoint_has_not_produced(self):
        complete = ("VERSION", CONFIG, INIT_LOCK)
        for missing in complete:
            with self.subTest(missing=missing):
                present = tuple(path for path in complete if path != missing)
                result = _run_probe(files=present, held_lock=None)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(missing, result.stderr)


if __name__ == "__main__":
    unittest.main()
