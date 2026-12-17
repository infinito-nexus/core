# covers: utils/recovery/base.py
from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.recovery.base import DirectoryRecovery


class _Recovery(DirectoryRecovery):
    unit_pattern = "svc-bkp-test*.service"


class TestDirectoryRecovery(unittest.TestCase):
    def _mk(self, td: str) -> tuple[Path, Path]:
        root = Path(td)
        source = root / "source"
        target = root / "target"
        source.mkdir()
        target.mkdir()
        (source / "restored.txt").write_text("from-snapshot")
        (target / "live.txt").write_text("pre-recover")
        return source, target

    def test_restore_carries_extended_attributes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            recovery = _Recovery(str(source), str(target))
            with mock.patch("utils.recovery.base.subprocess.run") as run:
                recovery.restore()
            self.assertEqual(
                run.call_args.args[0][:2],
                ["rsync", "-aHAX"],
                "a restore without -X returns the payload byte-identical while "
                "every xattr-backed application (OpenCloud posixfs) reads the "
                "tree as unknown",
            )

    def test_missing_unit_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            recovery = _Recovery(str(source), str(target))

            def fake_run(cmd, **kwargs):
                result = mock.Mock()
                result.stdout = ""
                return result

            with (
                mock.patch("utils.recovery.base.subprocess.run", side_effect=fake_run),
                self.assertRaises(SystemExit),
            ):
                recovery.backup_target()

    def test_missing_target_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            with self.assertRaises(SystemExit):
                _Recovery(str(source), str(target / "absent"))

    def test_unit_pattern_is_mandatory(self) -> None:
        class _NoUnit(DirectoryRecovery):
            pass

        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            with self.assertRaises(ValueError):
                _NoUnit(str(source), str(target))


if __name__ == "__main__":
    unittest.main()
