import os
import shlex
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.cache.files import read_text
from utils.recovery.layout import STAMP_FILE

from . import PROJECT_ROOT

shell = subprocess.run


def load_module():
    """
    Dynamically load the target script:
    roles/svc-bkp-remote-2-local/files/python/pull_specific_host.py
    relative to this test file.
    """
    target_path = (
        PROJECT_ROOT
        / "roles"
        / "svc-bkp-remote-2-local"
        / "files"
        / "python"
        / "pull_specific_host.py"
    )
    if not target_path.exists():
        raise FileNotFoundError(f"Cannot find script at {target_path}")
    spec = types.ModuleType("pull_specific_host_module")
    code = read_text(str(target_path))
    exec(compile(code, str(target_path), "exec"), spec.__dict__)
    return spec


class PullSpecificHostTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self.hash64 = "a" * 64
        self.host = "1.2.3.4"
        self.remote = f"backup@{self.host}"
        self.ssh = f'ssh {self.mod.SSH_OPTS} "{self.remote}"'

        self.backups_dir = os.environ["INFINITO_DIR_BACKUPS"]
        self.base = f"{self.backups_dir}/{self.hash64}/"

        self.backup_type = "backup-docker-to-local"
        self.type_dir = f"{self.base}{self.backup_type}/"

        self.last_local = f"{self.type_dir}20250101000000"
        self.last_remote = f"{self.type_dir}20250202000000"

    def _completed(self, stdout="", returncode=0):
        return subprocess.CompletedProcess(
            args="mock", returncode=returncode, stdout=stdout, stderr=""
        )

    def _run_side_effect_success(
        self, command, capture_output=True, shell=True, text=True, check=True
    ):
        cmd = command if isinstance(command, str) else " ".join(command)

        if cmd.startswith(f"{self.ssh} sha256sum /etc/machine-id"):
            return self._completed(stdout=f"{self.hash64}  /etc/machine-id\n")

        if cmd.startswith(
            f'{self.ssh} "find {self.base} -maxdepth 1 -type d -execdir basename {{}} ;"'
        ):
            return self._completed(stdout=f"{self.hash64}\n{self.backup_type}\n")

        if cmd.startswith(f"ls -d {self.type_dir}* | tail -1"):
            return self._completed(stdout=self.last_local)

        if cmd.startswith(
            f'{self.ssh} "ls -d {self.backups_dir}/{self.hash64}/{self.backup_type}/*"'
        ):
            return self._completed(stdout=f"{self.last_remote}\n")

        return self._completed(stdout="")

    def _run_side_effect_find_fail(
        self, command, capture_output=True, shell=True, text=True, check=True
    ):
        cmd = command if isinstance(command, str) else " ".join(command)

        if cmd.startswith(
            f'{self.ssh} "find {self.base} -maxdepth 1 -type d -execdir basename {{}} ;"'
        ):
            raise subprocess.CalledProcessError(
                returncode=1, cmd=cmd, output="", stderr="find: error"
            )

        if cmd.startswith(f"{self.ssh} sha256sum /etc/machine-id"):
            return self._completed(stdout=f"{self.hash64}  /etc/machine-id\n")

        return self._completed(stdout="")

    def _run_side_effect_no_types(
        self, command, capture_output=True, shell=True, text=True, check=True
    ):
        cmd = command if isinstance(command, str) else " ".join(command)

        if cmd.startswith(f"{self.ssh} sha256sum /etc/machine-id"):
            return self._completed(stdout=f"{self.hash64}  /etc/machine-id\n")

        if cmd.startswith(
            f'{self.ssh} "find {self.base} -maxdepth 1 -type d -execdir basename {{}} ;"'
        ):
            return self._completed(stdout="")

        return self._completed(stdout="")

    def _run_side_effect_no_remote_versions(
        self, command, capture_output=True, shell=True, text=True, check=True
    ):
        """
        Like success, but remote versions are empty -> should raise RuntimeError
        """
        cmd = command if isinstance(command, str) else " ".join(command)

        if cmd.startswith(f"{self.ssh} sha256sum /etc/machine-id"):
            return self._completed(stdout=f"{self.hash64}  /etc/machine-id\n")

        if cmd.startswith(
            f'{self.ssh} "find {self.base} -maxdepth 1 -type d -execdir basename {{}} ;"'
        ):
            return self._completed(stdout=f"{self.hash64}\n{self.backup_type}\n")

        if cmd.startswith(f"ls -d {self.type_dir}* | tail -1"):
            return self._completed(stdout=self.last_local)

        if cmd.startswith(
            f'{self.ssh} "ls -d {self.backups_dir}/{self.hash64}/{self.backup_type}/*"'
        ):
            return self._completed(stdout="")

        return self._completed(stdout="")

    @patch("time.sleep", new=lambda *a, **k: None)
    @patch("pathlib.Path.mkdir")
    @patch.object(os, "system")
    @patch.object(subprocess, "run")
    def test_success_rsync_zero_exit(self, mock_run, mock_system, _mkd):
        mock_run.side_effect = self._run_side_effect_success
        mock_system.return_value = 0

        self.mod.pull_backups(self.host, self.backups_dir)

        self.assertTrue(mock_system.called, "rsync (os.system) should be called")

    @patch("time.sleep", new=lambda *a, **k: None)
    @patch("pathlib.Path.mkdir")
    @patch.object(os, "system")
    @patch.object(subprocess, "run")
    def test_no_backup_types_exit_zero(self, mock_run, mock_system, _mkd):
        mock_run.side_effect = self._run_side_effect_no_types
        mock_system.return_value = 0

        self.mod.pull_backups(self.host, self.backups_dir)

        self.assertFalse(
            mock_system.called, "rsync should not be called when no types found"
        )

    @patch("time.sleep", new=lambda *a, **k: None)
    @patch("pathlib.Path.mkdir")
    @patch.object(os, "system")
    @patch.object(subprocess, "run")
    def test_find_failure_raises_called_process_error(
        self, mock_run, mock_system, _mkd
    ):
        mock_run.side_effect = self._run_side_effect_find_fail
        mock_system.return_value = 0

        with self.assertRaises(subprocess.CalledProcessError):
            self.mod.pull_backups(self.host, self.backups_dir)

        self.assertFalse(
            mock_system.called, "rsync should not be called when find fails"
        )

    @patch("time.sleep", new=lambda *a, **k: None)
    @patch("pathlib.Path.mkdir")
    @patch.object(os, "system")
    @patch.object(subprocess, "run")
    def test_rsync_fails_after_retries_raises_runtime_error(
        self, mock_run, mock_system, _mkd
    ):
        mock_run.side_effect = self._run_side_effect_success
        mock_system.side_effect = [1] * 12

        with self.assertRaises(RuntimeError):
            self.mod.pull_backups(self.host, self.backups_dir)

        self.assertEqual(
            mock_system.call_count, 12, "rsync should have retried 12 times"
        )

    @patch("time.sleep", new=lambda *a, **k: None)
    @patch("pathlib.Path.mkdir")
    @patch.object(os, "system")
    @patch.object(subprocess, "run")
    def test_no_remote_backups_raises_runtime_error(self, mock_run, mock_system, _mkd):
        mock_run.side_effect = self._run_side_effect_no_remote_versions
        mock_system.return_value = 0

        with self.assertRaises(RuntimeError) as cm:
            self.mod.pull_backups(self.host, self.backups_dir)

        self.assertIn("No remote backups found", str(cm.exception))
        self.assertFalse(
            mock_system.called,
            "rsync should not be called when no remote backups exist",
        )

    @patch("pathlib.Path.mkdir")
    @patch.object(os, "system")
    @patch.object(subprocess, "run")
    def test_an_answer_that_is_no_name_never_reaches_a_command(
        self, mock_run, mock_system, mock_mkdir
    ):
        machine = f"{self.ssh} sha256sum"
        types = f'{self.ssh} "find '
        versions = f'{self.ssh} "ls -d {self.type_dir}*"'
        for command, answer in (
            (machine, "$(id)" + "a" * 59),
            (machine, "a" * 63),
            (machine, "x/" + "a" * 62),
            (types, "$(id)"),
            (types, "a;id"),
            (types, "a b"),
            (types, "." * 2),
            (types, "a/b"),
            (versions, f"{self.type_dir}$(id)"),
            (versions, f"{self.type_dir}../x"),
            (versions, f"{self.type_dir}.."),
            (versions, "/etc"),
        ):

            def reply(sent, command=command, answer=answer, **options):
                if sent.startswith(command):
                    return self._completed(stdout=answer)
                return self._run_side_effect_success(sent, **options)

            with self.subTest(answer=answer):
                mock_run.reset_mock()
                mock_run.side_effect = reply
                with self.assertRaises(RuntimeError):
                    self.mod.pull_backups(self.host, self.backups_dir)
                self.assertTrue(mock_run.call_args.args[0].startswith(command))
        mock_system.assert_not_called()
        mock_mkdir.assert_not_called()


MANIFEST = "manifest.json"
SIGNS = (MANIFEST, STAMP_FILE)
VOLUME = tuple(f"files/shop/data/{name}" for name in ("a", *SIGNS, "z"))
EVERY = (*SIGNS, *VOLUME)


class FetchedGenerationTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.here, self.there = root / "here", root / "there"
        self.machine, self.backup_type = "a" * 64, "backup-kubernetes-to-local"
        version = f"{self.machine}/{self.backup_type}/20250202000000"
        self.fetched, self.saved = self.here / version, self.there / version
        for name in EVERY:
            self.write(self.saved / name)
        self.lost = None

    def write(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    def names(self, generation):
        return tuple(name for name in EVERY if (generation / name).exists())

    def answer(self, command, **options):
        """
        Args:
            command: what the program asks a shell.
            options: how it asks.

        Returns:
            The answer of the provider, or of this host where no ssh is meant.
        """
        if not command.startswith("ssh "):
            return shell(command, **options)
        answers = {
            "sha256sum": self.machine,
            "find": self.backup_type,
            "ls": str(self.fetched),
        }
        asked = shlex.split(command.replace(self.mod.SSH_OPTS, ""))[2:]
        said = answers[" ".join(asked).split()[0]]
        return subprocess.CompletedProcess(command, 0, stdout=said, stderr="")

    def rsync(self, command):
        """
        Args:
            command: what the program copies with. The files at the top go first.

        Returns:
            The wait status, not 0 where the file is reached that gets lost.
        """
        *options, source, destination = shlex.split(command)
        start = Path(source)
        if ":" in source:
            start = self.there / Path(source.split(":")[1]).relative_to(self.here)
        asked = [name for name in EVERY if f"--exclude=/{name}" not in options]
        if "--exclude=*" in options:
            asked = [name for name in EVERY if f"--include=/{name}" in options]
        for name in asked:
            if name == self.lost:
                return 12 << 8
            if (start / name).exists():
                self.write(Path(destination) / name)
        return 0

    def pull(self):
        with (
            patch("time.sleep"),
            patch.object(subprocess, "run", side_effect=self.answer),
            patch.object(os, "system", side_effect=self.rsync),
        ):
            self.mod.pull_backups("provider", str(self.here))

    def test_a_fetch_that_breaks_off_leaves_no_sign(self):
        *arrive, self.lost = VOLUME
        with self.assertRaises(RuntimeError):
            self.pull()
        self.assertEqual(self.names(self.fetched), tuple(arrive))

    def test_a_whole_generation_stays_whole_when_a_later_fetch_breaks(self):
        self.pull()
        for self.lost in (*SIGNS, VOLUME[-1]):
            with self.subTest(lost=self.lost):
                with self.assertRaises(RuntimeError):
                    self.pull()
                self.assertEqual(self.names(self.fetched), EVERY)

    def test_a_whole_fetch_leaves_the_signs(self):
        self.pull()
        self.assertEqual(self.names(self.fetched), EVERY)

    def test_a_generation_without_a_manifest_is_fetched_as_well(self):
        (self.saved / MANIFEST).unlink()
        self.pull()
        self.assertEqual(self.names(self.fetched), (STAMP_FILE, *VOLUME))


if __name__ == "__main__":
    unittest.main()
