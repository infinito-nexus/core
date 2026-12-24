"""The disc-space cleanup cleans only the pacman cache directories it can write."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles" / "sys-ctl-cln-disc-space" / "files" / "shell" / "script.sh"
)
STUBS = {
    "df": '#!/bin/sh\necho "Use%"\n',
    "find": "#!/bin/sh\nexit 0\n",
    "systemctl": "#!/bin/sh\nexit 1\n",
    "pacman": '#!/bin/sh\nprintf "%s\\n" "$*" >>"${STUB_LOG}"\n',
}
FIXTURES = Path(__file__).parent / "fixtures"
DAY = 24 * 60 * 60
BACKUPS_UNIT = "sys-ctl-cln-bkps.example.service"
DOCKER_UNIT = "sys-ctl-cln-docker.example.service"
CLEAN_BACKUPS = f"systemctl start {BACKUPS_UNIT}"
CLEAN_DOCKER = f"systemctl start {DOCKER_UNIT}"
CLEAN_APPS = "apps pressure"


class TestPacmanCleanup(unittest.TestCase):
    def test_a_cache_dir_it_cannot_write_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            writable = Path(tmp) / "shared" / "pacman"
            writable.mkdir(parents=True)
            unwritable = Path(tmp) / "host-pkg-not-writable"
            for name, body in STUBS.items():
                stub = bin_dir / name
                stub.write_text(body)
                stub.chmod(0o755)
            (bin_dir / "pacman-conf").symlink_to(FIXTURES / "pacman-conf.sh")
            for name in ("sed", "yes"):
                (bin_dir / name).symlink_to(shutil.which(name))
            log = Path(tmp) / "pacman.log"
            log.touch()
            done = subprocess.run(
                ["/bin/sh", str(SCRIPT), "90", "--force"],
                env={
                    "PATH": str(bin_dir),
                    "STUB_LOG": str(log),
                    "STUB_UNWRITABLE": str(unwritable),
                    "STUB_WRITABLE": str(writable),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(calls, [f"-Sc --cachedir {writable}/"])


class TestApplicationCollectors(unittest.TestCase):
    def test_the_dispatcher_runs_in_pressure_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            log = Path(tmp) / "dispatcher.log"
            stubs = {**STUBS, "docker": "#!/bin/sh\nexit 0\n"}
            for name, body in stubs.items():
                stub = bin_dir / name
                stub.write_text(body)
                stub.chmod(0o755)
            (bin_dir / "sed").symlink_to(shutil.which("sed"))
            done = subprocess.run(
                ["/bin/sh", str(SCRIPT), "90", "--force"],
                env={
                    "PATH": str(bin_dir),
                    "SYS_SERVICE_CLEANUP_APPS_SCRIPT": str(FIXTURES / "dispatcher.sh"),
                    "STUB_DISPATCHER_LOG": str(log),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(calls, ["pressure"])


class TestDiscSpacePressure(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.tmp_dir = root / "tmp"
        self.pacman_cache = root / "pacman-cache"
        self.bin_dir = root / "bin"
        for directory in (self.tmp_dir, self.pacman_cache, self.bin_dir):
            directory.mkdir()
        self.log = root / "calls.log"
        self.log.touch()
        for name in ("df", "find", "systemctl"):
            (self.bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        (self.bin_dir / "apps").symlink_to(FIXTURES / "log_call.sh")
        for name in ("bash", "sed", "yes"):
            (self.bin_dir / name).symlink_to(shutil.which(name))
        self.env = {
            "PATH": str(self.bin_dir),
            "SYS_SERVICE_CLEANUP_APPS_SCRIPT": str(self.bin_dir / "apps"),
            "SYS_SERVICE_CLEANUP_BACKUPS": BACKUPS_UNIT,
            "SYS_SERVICE_CLEANUP_DOCKER": DOCKER_UNIT,
            "STUB_FAILING": "nothing",
            "STUB_LOG": str(self.log),
            "STUB_REAL_FIND": shutil.which("find"),
            "STUB_TMP": str(self.tmp_dir),
            "STUB_UNITS": f"{BACKUPS_UNIT} {DOCKER_UNIT}",
            "STUB_UNWRITABLE": str(root / "absent"),
            "STUB_WRITABLE": str(self.pacman_cache),
        }

    def install_docker(self) -> None:
        (self.bin_dir / "docker").symlink_to(FIXTURES / "log_call.sh")

    def install_pacman(self) -> None:
        (self.bin_dir / "pacman").symlink_to(FIXTURES / "log_call.sh")
        (self.bin_dir / "pacman-conf").symlink_to(FIXTURES / "pacman-conf.sh")

    def clean(self, *usage: str, **env: str) -> tuple[int, list[str]]:
        """
        Args:
            usage: the ``Use%`` cell of every filesystem ``df`` lists; the
                limit is 85 percent.
            env: variables that replace the ones of a fully deployed host.

        Returns:
            The exit status and the logged calls of this run.
        """
        self.log.write_text("")
        df = "\n".join(["Use%", *(f"{cell:>4}" for cell in usage)])
        done = subprocess.run(
            ["/bin/sh", str(SCRIPT), "85"],
            env={**self.env, "STUB_DF": df, **env},
            capture_output=True,
            text=True,
            check=False,
        )
        calls = self.log.read_text()  # nocheck: cache-read tempdir
        return done.returncode, calls.splitlines()

    def tmp_file(self, name: str, *, read_days_ago: int, written_days_ago: int) -> None:
        path = self.tmp_dir / name
        path.touch()
        now = time.time()
        os.utime(path, (now - read_days_ago * DAY, now - written_days_ago * DAY))

    def test_filesystems_up_to_the_limit_leave_everything_alone(self) -> None:
        self.install_docker()
        self.tmp_file("stale", read_days_ago=99, written_days_ago=99)
        code, calls = self.clean("9%", "85%")
        self.assertEqual(calls, [])
        self.assertTrue((self.tmp_dir / "stale").exists())
        self.assertEqual(code, 0)

    def test_one_filesystem_above_the_limit_frees_every_source(self) -> None:
        self.install_docker()
        code, calls = self.clean("40%", "86%", "10%")
        self.assertCountEqual(calls, [CLEAN_BACKUPS, CLEAN_DOCKER, CLEAN_APPS])
        self.assertEqual(code, 0)

    def test_only_files_nobody_read_for_over_ten_days_leave_tmp(self) -> None:
        self.tmp_file("stale", read_days_ago=12, written_days_ago=12)
        self.tmp_file("read-lately", read_days_ago=9, written_days_ago=99)
        (self.tmp_dir / "folder").mkdir()
        self.tmp_file("folder/stale", read_days_ago=12, written_days_ago=12)
        os.utime(self.tmp_dir / "folder", (0, 0))
        self.clean("86%")
        left = {
            str(path.relative_to(self.tmp_dir))
            for path in self.tmp_dir.rglob("*")  # nocheck: project-walk tempdir
        }
        self.assertEqual(left, {"read-lately", "folder"})

    def test_a_unit_that_is_not_deployed_is_skipped_instead_of_failing(self) -> None:
        self.install_docker()
        for deployed, expected in (
            (BACKUPS_UNIT, [CLEAN_BACKUPS, CLEAN_APPS]),
            (DOCKER_UNIT, [CLEAN_DOCKER, CLEAN_APPS]),
        ):
            with self.subTest(deployed=deployed):
                code, calls = self.clean("86%", STUB_UNITS=deployed)
                self.assertCountEqual(calls, expected)
                self.assertEqual(code, 0)

    def test_a_host_without_docker_cleans_neither_docker_nor_applications(self) -> None:
        code, calls = self.clean("86%")
        self.assertEqual(calls, [CLEAN_BACKUPS])
        self.assertEqual(code, 0)

    def test_every_failing_step_ends_the_run_with_a_status_of_its_own(self) -> None:
        self.install_docker()
        self.install_pacman()
        statuses = {}
        for step in ("find", CLEAN_BACKUPS, CLEAN_DOCKER, CLEAN_APPS, "pacman"):
            with self.subTest(step=step):
                code, calls = self.clean("86%", STUB_FAILING=step)
                self.assertNotEqual(code, 0, "the unit must end as failed")
                self.assertNotIn(code, statuses, f"{step} hides behind another step")
                last = calls[-1] if calls else "find"
                self.assertTrue(last.startswith(step), f"went on after {step}: {calls}")
                statuses[code] = step


if __name__ == "__main__":
    unittest.main()
