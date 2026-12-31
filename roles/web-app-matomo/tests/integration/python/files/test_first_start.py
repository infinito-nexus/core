from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.lint.repository import dockerfile_instructions
from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = PROJECT_ROOT / "roles/web-app-matomo"
DOCKERFILE = ROLE / "templates/Dockerfile.j2"
SHELL_DIR = ROLE / "files/shell"
FIXTURES = Path(__file__).parent / "fixtures"
STOCK_ENTRYPOINT = FIXTURES / "stock-entrypoint.sh"
STOCK_COMMAND = ["apache2-foreground"]
OWNER = f"{os.getuid()}:{os.getgid()}"
RECORD = ".release-copy.gitkeep"
KILLED = -9

RELEASE = {
    "matomo.php": "tracker",
    "index.php": "front controller",
    "core/Version.php": "    public const VERSION = '6.0.0';\n",
    "core/Updates/6.0.0-b6.php": "creates a table",
    "vendor/autoload.php": "autoload",
    "plugins/CoreHome/plugin.json": "{}",
    "config/global.ini.php": "release defaults",
}

OLDER = {
    "matomo.php": "older tracker",
    "core/Version.php": "    public const VERSION = '5.14.3';\n",
    "core/Dropped.php": "older",
    "config/config.ini.php": "[database]\n",
}


def _content(path: Path) -> str:
    return path.read_text()  # nocheck: cache-read tempdir fixture the script rewrites


class TestFirstStart(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.release = self.root / "release"
        self.volume = self.root / "volume"
        self.volume.mkdir()
        self.copies = self.root / "copies.log"
        self.copies.touch()
        self._write(self.release, RELEASE)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self._command(STOCK_COMMAND[0], "echo serving")
        (self.bin / "cp").symlink_to(FIXTURES / "cp.sh")
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_CP": str(shutil.which("cp")),
            "STUB_RELEASE_DIR": str(self.release),
            "STUB_VOLUME_DIR": str(self.volume),
            "STUB_COPIES_LOG": str(self.copies),
            "STUB_COPY_FAILURE": "none",
            "MATOMO_RELEASE_DIR": str(self.release),
            "MATOMO_RUNTIME_OWNER": OWNER,
        }

    def _command(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def _write(self, tree: Path, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def _start_command(self) -> list[str]:
        """
        Returns:
            ENTRYPOINT plus CMD of the image the role builds, with the paths of
            the image replaced by local ones. Without an own ENTRYPOINT the
            image keeps both of the stock image.
        """
        declared = dict(dockerfile_instructions(read_text(str(DOCKERFILE))))
        if "ENTRYPOINT" not in declared:
            return ["sh", str(STOCK_ENTRYPOINT), *STOCK_COMMAND]
        local = {
            "/usr/local/bin/first_start.sh": str(SHELL_DIR / "first_start.sh"),
            "/entrypoint.sh": str(STOCK_ENTRYPOINT),
        }
        entrypoint = [local[part] for part in json.loads(declared["ENTRYPOINT"])]
        return ["sh", *entrypoint, *json.loads(declared["CMD"])]

    def _spawn(self, command: list[str], failure: str) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            command,
            cwd=self.volume,
            env={**self.env, "STUB_COPY_FAILURE": failure},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def _start(self) -> None:
        process = self._spawn(self._start_command(), "none")
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 0, err)
        self.assertEqual(out, "serving\n")

    def _cut_short(self) -> None:
        process = self._spawn(self._start_command(), "killed")
        out, _ = process.communicate(timeout=30)
        self.assertEqual(process.returncode, KILLED)
        self.assertEqual(out, "")
        self.assertTrue((self.volume / "matomo.php").is_file())
        self.assertFalse((self.volume / "vendor/autoload.php").exists())

    def _upgrade_command(self) -> list[str]:
        script = str(SHELL_DIR / "upgrade_code.sh")
        return ["sh", script, str(self.release), str(self.volume), OWNER]

    def _upgrade(self, failure: str) -> tuple[int, str]:
        """
        Args:
            failure: how the copy of the upgrade ends, as in ``STUB_COPY_FAILURE``.

        Returns:
            Exit status and output of the upgrade script.
        """
        process = self._spawn(self._upgrade_command(), failure)
        out, _ = process.communicate(timeout=30)
        return process.returncode, out

    def _copies(self) -> int:
        return len(_content(self.copies).splitlines())

    def _tree(self) -> dict[str, str]:
        return {
            str(path.relative_to(self.volume)): _content(path)
            for path in self.volume.rglob("*")  # nocheck: project-walk tempdir volume
            if path.is_file()
        }

    def _assert_holds(self, files: dict[str, str]) -> None:
        tree = self._tree()
        self.assertEqual({name: tree.get(name) for name in files}, files)

    def test_a_fresh_volume_gets_the_release_and_serves(self) -> None:
        self._start()

        self._assert_holds(RELEASE)
        self.assertEqual(self._copies(), 1)

    def test_a_copy_cut_short_is_completed_at_the_next_start(self) -> None:
        self._cut_short()

        self._start()

        self._assert_holds(RELEASE)

    def test_a_copy_cut_short_again_and_again_is_completed_in_the_end(self) -> None:
        self._cut_short()
        self._cut_short()

        self._start()

        self._assert_holds(RELEASE)

    def test_a_copy_that_failed_is_not_taken_for_a_finished_one(self) -> None:
        process = self._spawn(self._start_command(), "error")
        out, _ = process.communicate(timeout=30)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(out, "")

        self._start()

        self._assert_holds(RELEASE)

    def test_a_copy_that_did_not_reach_the_disk_is_repeated(self) -> None:
        self._command("sync", '[ "$1" != -f ]')
        process = self._spawn(self._start_command(), "none")
        out, _ = process.communicate(timeout=30)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(out, "")
        (self.bin / "sync").unlink()
        (self.volume / "vendor/autoload.php").write_text("")

        self._start()

        self._assert_holds(RELEASE)

    def test_a_half_volume_of_the_stock_entrypoint_is_completed(self) -> None:
        self._write(self.volume, {"matomo.php": "tracker", "index.php": "front co"})

        self._start()

        self._assert_holds(RELEASE)

    def test_a_copy_cut_short_beside_a_restored_config_is_completed(self) -> None:
        restored = {"config/config.ini.php": "[database]\n"}
        self._write(self.volume, restored)
        self._cut_short()

        self._start()

        self._assert_holds(RELEASE | restored)

    def test_the_completion_keeps_what_the_person_added(self) -> None:
        added = {
            "config/config.ini.php.bak": "[database]\n",
            "misc/user/logo.svg": "<svg/>",
            "plugins/MarketplacePlugin/plugin.json": "{}",
            "robots.txt": "Disallow: /\n",
        }
        self._cut_short()
        self._write(self.volume, added)

        self._start()

        self._assert_holds(RELEASE | added)

    def test_an_installed_volume_without_a_record_is_not_touched(self) -> None:
        installed = {
            "matomo.php": "older tracker",
            "core/Version.php": "5.14.3",
            "config/config.ini.php": "[database]\n",
        }
        self._write(self.volume, installed)

        self._start()

        self.assertEqual(self._tree(), installed)

    def test_a_complete_volume_is_not_copied_again_before_the_install(self) -> None:
        self._start()
        self._write(self.volume, {"index.php": "edited"})

        self._start()

        self.assertEqual(self._copies(), 1)
        self.assertEqual(_content(self.volume / "index.php"), "edited")

    def test_a_volume_that_lost_matomo_php_gets_the_release_again(self) -> None:
        self._start()
        (self.volume / "matomo.php").unlink()
        (self.volume / "vendor/autoload.php").unlink()
        self._cut_short()

        self._start()

        self._assert_holds(RELEASE)

    def test_a_second_replica_waits_for_the_copy_and_does_not_repeat_it(self) -> None:
        with (self.volume / RECORD).open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            replica = self._spawn(self._start_command(), "none")
            with self.assertRaises(subprocess.TimeoutExpired):
                replica.wait(timeout=2)
            self.assertEqual(self._copies(), 0)
            self._write(self.volume, RELEASE)
            held.write("complete\n")
        out, err = replica.communicate(timeout=30)

        self.assertEqual(replica.returncode, 0, err)
        self.assertEqual(out, "serving\n")
        self.assertEqual(self._copies(), 0)

    def test_replicas_that_start_together_copy_the_release_once(self) -> None:
        for attempt in range(20):
            with self.subTest(attempt=attempt):
                shutil.rmtree(self.volume)
                self.volume.mkdir()
                self.copies.write_text("")
                replicas = [
                    self._spawn(self._start_command(), "none") for _ in range(2)
                ]
                served = [replica.communicate(timeout=30)[0] for replica in replicas]

                self.assertEqual(served, ["serving\n", "serving\n"])
                self.assertEqual(self._copies(), 1)

    def test_an_upgrade_waits_for_a_start_that_copies(self) -> None:
        self._write(self.volume, OLDER)
        with (self.volume / RECORD).open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            upgrade = self._spawn(self._upgrade_command(), "none")
            with self.assertRaises(subprocess.TimeoutExpired):
                upgrade.wait(timeout=2)
            self.assertEqual(self._copies(), 0)
        out, err = upgrade.communicate(timeout=30)

        self.assertEqual(out, "upgraded 5.14.3 6.0.0\n", err)

    def test_an_upgrade_that_waited_for_another_one_does_not_repeat_it(self) -> None:
        self._write(self.volume, OLDER)
        with (self.volume / RECORD).open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            upgrade = self._spawn(self._upgrade_command(), "none")
            with self.assertRaises(subprocess.TimeoutExpired):
                upgrade.wait(timeout=2)
            self._write(self.volume, RELEASE)
        out, err = upgrade.communicate(timeout=30)

        self.assertEqual(out, "current 6.0.0\n", err)
        self.assertEqual(self._copies(), 0)

    def test_a_dead_link_in_the_place_of_a_release_file_is_replaced(self) -> None:
        self._cut_short()
        (self.volume / "index.php").symlink_to("gone")

        self._start()

        self._assert_holds(RELEASE)

    def test_a_copy_gets_its_owner_and_reaches_the_disk_before_it_counts(self) -> None:
        for name in ("chown", "sync"):
            self._command(name, f'echo {name} "$@" >>"${{STUB_COPIES_LOG}}"')

        self._start()

        self.assertEqual(
            _content(self.copies).splitlines(),
            [
                f"sync {RECORD}",
                "copy",
                f"chown -R {OWNER} .",
                "sync -f .",
                f"chown {OWNER} ./core/Version.php.new",
                "sync -f .",
            ],
        )
        self.copies.write_text("")
        self._write(self.volume, OLDER)
        self.assertEqual(self._upgrade("none"), (0, "upgraded 5.14.3 6.0.0\n"))
        self.assertEqual(
            _content(self.copies).splitlines(),
            [
                f"sync {self.volume}/.release-upgrade.gitkeep",
                "copy",
                f"chown -R {OWNER} {self.volume}",
                f"sync -f {self.volume}",
                f"chown {OWNER} {self.volume}/core/Version.php.new",
                f"sync -f {self.volume}",
            ],
        )

    def test_the_release_number_arrives_after_every_other_file(self) -> None:
        self._command("sync", '[ "$1" != -f ]')
        cut_upgrade = {".release-upgrade.gitkeep": "5.14.3\n"}
        for command, before in (
            (self._upgrade_command(), {}),
            (self._start_command(), cut_upgrade),
        ):
            with self.subTest(command=command[1]):
                shutil.rmtree(self.volume)
                self._write(self.volume, OLDER | before)

                process = self._spawn(command, "none")
                process.communicate(timeout=30)

                self.assertNotEqual(process.returncode, 0)
                self._assert_holds(
                    RELEASE | {"core/Version.php": OLDER["core/Version.php"]}
                )

    def test_the_web_root_gets_the_mode_of_the_release(self) -> None:
        self.release.chmod(0o750)
        for command, before in (
            (self._start_command(), {}),
            (self._upgrade_command(), OLDER),
        ):
            with self.subTest(command=command[1]):
                shutil.rmtree(self.volume)
                self.volume.mkdir()
                self._write(self.volume, before)
                self.volume.chmod(0o1777)

                process = self._spawn(command, "none")
                _, err = process.communicate(timeout=30)

                self.assertEqual(process.returncode, 0, err)
                self.assertEqual(self.volume.stat().st_mode & 0o7777, 0o750)

    def test_the_served_command_does_not_hold_the_lock(self) -> None:
        self._command(STOCK_COMMAND[0], "echo serving\nexec sleep 30")
        first = self._spawn(self._start_command(), "none")
        self.assertEqual(first.stdout.readline(), "serving\n")

        with (self.volume / RECORD).open("a") as record:
            fcntl.flock(record, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_record_that_is_no_regular_file_is_replaced(self) -> None:
        outside = self.root / "outside"
        outside.write_text("kept")
        (self.volume / RECORD).symlink_to(outside)

        self._start()

        self._assert_holds(RELEASE)
        self.assertEqual(_content(outside), "kept")
        self.assertFalse((self.volume / RECORD).is_symlink())

    def test_an_older_image_does_not_replace_a_volume_cut_short(self) -> None:
        self._write(self.volume, OLDER)
        self.assertEqual(self._upgrade("killed"), (KILLED, ""))
        for shipped, code, printed in (
            ("5.9.0", 1, ""),
            ("5.14.3", 0, "serving\n"),
        ):
            with self.subTest(shipped=shipped):
                version = f"    public const VERSION = '{shipped}';\n"
                self._write(self.release, {"core/Version.php": version})
                copies = self._copies()

                process = self._spawn(self._start_command(), "none")
                out, err = process.communicate(timeout=30)

                self.assertEqual((process.returncode, out), (code, printed), err)
                self.assertEqual(self._copies() - copies, 1 - code)

    def test_an_upgrade_cut_short_serves_whole_code_and_is_repeated(self) -> None:
        self._write(self.volume, OLDER)
        self.assertEqual(self._upgrade("killed"), (KILLED, ""))
        self.assertFalse((self.volume / "vendor/autoload.php").exists())

        self._start()

        self._assert_holds(RELEASE | {"config/config.ini.php": "[database]\n"})
        self.assertEqual(self._upgrade("none"), (0, "upgraded 5.14.3 6.0.0\n"))
        self.assertFalse((self.volume / "core/Dropped.php").exists())
        copies = self._copies()
        self._start()
        self.assertEqual(self._copies(), copies)


if __name__ == "__main__":
    unittest.main()
