# covers: roles/svc-bkp-kubernetes-2-local/files/python/script.py utils/kubernetes/backup/**
from __future__ import annotations

import contextlib
import importlib.util
import io
from unittest import TestCase, main, mock

from utils import PROJECT_ROOT
from utils.kubernetes.backup.errors import BackupError

SCRIPT = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files/python/script.py"
spec = importlib.util.spec_from_file_location("backup_script", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


class TestMain(TestCase):
    def _main(self, *arguments: str, **parts: mock.Mock) -> tuple[int, str, str]:
        """
        Args:
            arguments: what the timer calls the program with, after the settings.
            parts: what stands for the functions of the backup.

        Returns:
            How the program ends, what it says, and what it reports as an error.
        """
        said, wrong = io.StringIO(), io.StringIO()
        around = {"load": mock.Mock(), "Cluster": mock.Mock(), **parts}
        with (
            mock.patch.multiple(script, **around),
            mock.patch.object(script.os, "umask"),
            mock.patch.object(script.signal, "signal"),
            contextlib.redirect_stdout(said),
            contextlib.redirect_stderr(wrong),
        ):
            code = script.main(["settings.json", *arguments])
        return code, said.getvalue(), wrong.getvalue()

    def test_a_backup_that_misses_something_fails_and_names_it(self) -> None:
        for fault in (BackupError("web-app-x is missing"), OSError("disk full")):
            with self.subTest(fault):
                code, said, wrong = self._main(back_up=mock.Mock(side_effect=fault))
                self.assertEqual((1, ""), (code, said))
                self.assertIn(str(fault), wrong)

    def test_a_finished_backup_names_its_generation(self) -> None:
        code, said, _ = self._main(back_up=mock.Mock(return_value="/backups/7"))
        self.assertEqual(0, code)
        self.assertIn("/backups/7", said)

    def test_a_resume_starts_what_stands_still_and_saves_nothing(self) -> None:
        back_up = mock.Mock()
        resume = mock.Mock(return_value=["web-app-x", "web-app-y"])
        code, said, _ = self._main("--resume", back_up=back_up, resume=resume)
        self.assertEqual(0, code)
        self.assertEqual(2, len(said.splitlines()))
        back_up.assert_not_called()


if __name__ == "__main__":
    main()
