from __future__ import annotations

import filecmp
import hashlib
import os
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jinja2 import Template, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.recovery.layout import STAMP_FILE

ROLES = PROJECT_ROOT / "roles"
PROGRAM = ROLES / "svc-bkp-remote-2-local/files/python/pull_specific_host.py"
ACCOUNT = ROLES / "user-backup"
HOST = Path(__file__).parent / "fixtures" / "host"
BACKUP_TYPE = "backup-kubernetes-to-local"
VOLUME = "files/shop/data"
MANIFEST = "manifest.json"
BREAKS_AFTER = 50_000
TRIES = 12
FILES = {
    MANIFEST: b"complete",
    STAMP_FILE: b"whole",
    f"{VOLUME}/{MANIFEST}": b"of the app",
    f"{VOLUME}/upload": os.urandom(2 * TRIES * BREAKS_AFTER),
}

system = os.system


@unittest.skipUnless(shutil.which("rsync"), "it copies with the real rsync")
class TestTheSignsArriveLast(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        machine_id, name_of_host = root / "machine-id", b"provider\n"
        machine_id.write_bytes(name_of_host)
        machine = hashlib.sha256(name_of_host).hexdigest()
        self.here, there = root / "here", root / "there"
        self.fetched, self.saved = (
            backups / machine / BACKUP_TYPE / "20250101000000"
            for backups in (self.here, there)
        )
        self.here.mkdir()
        for name, content in FILES.items():
            (self.saved / name).parent.mkdir(parents=True, exist_ok=True)
            (self.saved / name).write_bytes(content)
        sender = root / "sender"
        shutil.copyfile(ACCOUNT / "files/shell/rsync_sender.sh", sender)
        sender.chmod(0o755)
        wrapper = root / "wrapper"
        wrapper.write_text(
            Template(
                read_text(str(ACCOUNT / "templates/ssh-wrapper.sh.j2")),
                autoescape=select_autoescape(default_for_string=False),
            )
            .render(
                DIR_BACKUPS=str(there),
                BACKUP_REPOSITORIES=[BACKUP_TYPE],
                USER_BACKUP_RSYNC_SENDER=str(sender),
            )
            .replace("/etc/machine-id", str(machine_id))
        )
        self.environment = {
            "PATH": f"{HOST}:{os.environ['PATH']}",
            "HERE": str(self.here),
            "THERE": str(there),
            "MACHINE_ID": str(machine_id),
            "WRAPPER": str(wrapper),
            "LINE": "",
        }

    def arrived(self) -> list[str]:
        """
        Returns:
            The files that are the same on both hosts, byte for byte.
        """
        return filecmp.cmpfiles(self.saved, self.fetched, FILES, shallow=False)[0]

    def pull(self, **environment: str) -> None:
        """
        Args:
            environment: what differs from a line that holds.
        """
        with (
            patch("time.sleep"),
            patch.dict(os.environ, {**self.environment, **environment}),
        ):
            runpy.run_path(str(PROGRAM))["pull_backups"]("provider", str(self.here))

    def test_a_line_that_breaks_leaves_no_sign(self) -> None:
        with self.assertRaises(RuntimeError):
            self.pull(LINE=str(BREAKS_AFTER))
        self.assertTrue((self.fetched / VOLUME / MANIFEST).exists())
        for sign in (MANIFEST, STAMP_FILE):
            with self.subTest(sign=sign):
                self.assertFalse((self.fetched / sign).exists())

    def test_a_later_fetch_never_takes_the_manifest_away(self) -> None:
        there = []

        def copy(command: str) -> int:
            status = system(command)
            there.append((self.fetched / MANIFEST).exists())
            return status

        self.pull()
        with patch.object(os, "system", copy):
            self.pull()
        self.assertTrue(there)
        self.assertTrue(all(there))

    def test_a_line_that_holds_leaves_the_manifest(self) -> None:
        self.pull()
        self.assertEqual(self.arrived(), [*FILES])

    def test_a_try_after_a_broken_one_completes_the_generation(self) -> None:
        with self.assertRaises(RuntimeError):
            self.pull(LINE=str(BREAKS_AFTER))
        self.pull()
        self.assertEqual(self.arrived(), [*FILES])

    def test_a_generation_without_a_manifest_is_fetched_as_well(self) -> None:
        (self.saved / MANIFEST).unlink()
        self.pull()
        self.assertEqual(self.arrived(), [name for name in FILES if name != MANIFEST])
        self.assertFalse((self.fetched / MANIFEST).exists())

    def test_a_folder_in_the_place_of_the_manifest_stops_no_later_fetch(self) -> None:
        (self.saved / MANIFEST).unlink()
        (self.saved / MANIFEST).mkdir()
        for fetch in ("first", "second"):
            with self.subTest(fetch=fetch):
                self.pull()
                self.assertEqual(
                    self.arrived(), [name for name in FILES if name != MANIFEST]
                )
                self.assertFalse((self.fetched / MANIFEST).exists())

    def test_a_backup_that_starts_meanwhile_does_not_stop_the_fetch(self) -> None:
        def copy(command: str) -> int:
            status = system(command)
            if (self.fetched / VOLUME).exists():
                self.saved.with_name("20250102000000").mkdir(exist_ok=True)
            return status

        with patch.object(os, "system", copy):
            self.pull()
        self.assertEqual(self.arrived(), [*FILES])


if __name__ == "__main__":
    unittest.main()
