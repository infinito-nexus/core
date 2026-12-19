from __future__ import annotations

import importlib
import os
import tempfile
import unittest
import unittest.mock as mock

_unit = importlib.import_module("tests.unit.python.utils.recovery.test_base")

_Recovery = _unit._Recovery


class TestDirectoryRecovery(unittest.TestCase):
    _mk = _unit.TestDirectoryRecovery._mk

    def test_run_starts_backup_unit_then_mirrors_source(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            recovery = _Recovery(str(source), str(target))
            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                result = mock.Mock()
                if cmd[:2] == ["systemctl", "list-unit-files"]:
                    result.stdout = "svc-bkp-test.1.example.service enabled\n"
                    return result
                if cmd[:2] == ["systemctl", "start"]:
                    return result
                return mock.DEFAULT

            with mock.patch(
                "utils.recovery.base.subprocess.run", side_effect=fake_run
            ) as run:
                run.side_effect = fake_run
                recovery.backup_target()

            self.assertEqual(
                calls[1], ["systemctl", "start", "svc-bkp-test.1.example.service"]
            )

            recovery.restore()
            restored = target / "restored.txt"
            text = restored.read_text()  # nocheck: cache-read - tempdir fixture
            self.assertEqual(text, "from-snapshot")
            self.assertFalse((target / "live.txt").exists())

    def test_restore_keeps_user_xattrs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            os.setxattr(source / "restored.txt", "user.oc.id", b"space-1")
            _Recovery(str(source), str(target)).restore()
            self.assertEqual(
                os.getxattr(target / "restored.txt", "user.oc.id"), b"space-1"
            )

    def test_no_safety_backup_skips_unit_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            source, target = self._mk(td)
            recovery = _Recovery(str(source), str(target), service_backup=False)
            with mock.patch.object(recovery, "backup_target") as backup:
                recovery.run()
            backup.assert_not_called()
            restored = target / "restored.txt"
            text = restored.read_text()  # nocheck: cache-read - tempdir fixture
            self.assertEqual(text, "from-snapshot")


if __name__ == "__main__":
    unittest.main()
