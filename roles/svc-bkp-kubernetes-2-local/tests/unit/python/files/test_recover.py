# covers: roles/svc-bkp-kubernetes-2-local/files/python/recover.py utils/kubernetes/backup/** utils/recovery/base.py
from __future__ import annotations

import importlib.util
import subprocess
import tempfile
from typing import Any
from unittest import TestCase, main, mock

from utils import PROJECT_ROOT
from utils.kubernetes.backup.errors import BackupError

SCRIPT = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files/python/recover.py"
spec = importlib.util.spec_from_file_location("backup_recover", SCRIPT)
recover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recover)


class TestRecover(TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.call = ["recover.py", f"{folder.name}/settings.json", folder.name]
        for name in ("load", "Cluster"):
            patch = mock.patch.object(recover, name)
            patch.start()
            self.addCleanup(patch.stop)

    def _asked(self, *arguments: str) -> Any:
        """
        Args:
            arguments: what the administrator adds to the call.

        Returns:
            The recovery the program started.
        """
        with (
            mock.patch.object(recover.sys, "argv", [*self.call, *arguments]),
            mock.patch.object(
                recover.KubernetesRecovery, "run", autospec=True, return_value=0
            ) as run,
        ):
            self.assertEqual(0, recover.main())
        run.assert_called_once()
        return run.call_args.args[0]

    def test_the_cluster_is_saved_first_unless_the_administrator_says_no(self) -> None:
        self.assertTrue(self._asked().service_backup)
        self.assertFalse(self._asked("--no-safety-backup").service_backup)

    def test_an_incomplete_app_comes_back_only_when_asked_for(self) -> None:
        self.assertFalse(self._asked("web-app-x").is_incomplete_enough)
        self.assertTrue(self._asked("web-app-x", "--incomplete").is_incomplete_enough)

    def test_a_failed_safety_backup_stops_before_anything_is_replaced(self) -> None:
        asked = self._asked()
        failed = subprocess.CalledProcessError(1, "systemctl")
        with (
            mock.patch.object(
                recover.DirectoryRecovery, "backup_target", side_effect=failed
            ),
            self.assertRaisesRegex(SystemExit, "nothing was replaced"),
        ):
            asked.backup_target()

    def test_a_generation_that_cannot_be_restored_ends_with_its_reason(self) -> None:
        asked = self._asked()
        with mock.patch.object(recover, "Restore") as restore:
            restore.return_value.plan.side_effect = BackupError("no volume data")
            with self.assertRaisesRegex(SystemExit, "no volume data"):
                asked.run()
            restore.return_value.run.assert_not_called()


if __name__ == "__main__":
    main()
