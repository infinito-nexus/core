import base64
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-kix/files/shell/object_icon_sync.sh"
CONSOLE_STUB = Path(__file__).parent / "fixtures" / "console.sh"
IMPORT, PUBLISH = "Admin::ObjectIcon::Import", "Admin::ObjectIcon::SyncAllToFS"
DONE = "Imported 1/1 icons"
LOGO = b"\x89PNG\r\n\x1a\n\x00\xff" * 20 + b"\n"


class TestObjectIconSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.calls = self.dir / "calls"
        self.markers = self.dir / "design markers"

    def run_script(self, state, picture, says, fail):
        self.calls.write_text("", encoding="utf-8")
        return subprocess.run(
            ["sh", str(SCRIPT), "logo", state, str(CONSOLE_STUB), str(self.markers)],
            input=base64.encodebytes(picture).decode(),
            env={
                **os.environ,
                "STUB_DIR": str(self.dir),
                "STUB_IMPORT_SAYS": says,
                "STUB_FAIL": fail,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def sync(self, state, picture):
        done = self.run_script(state, picture, DONE, "")
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.calls.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return done.stdout.strip(), calls.split()

    def test_an_icon_is_imported_and_published_only_when_it_changed(self):
        for picture in (LOGO, b"another picture"):
            with self.subTest(picture=picture):
                self.assertEqual(
                    self.sync("present", picture), ("CONVERGED", [IMPORT, PUBLISH])
                )
                imported = self.dir / "imported"
                self.assertEqual(
                    imported.read_bytes(),  # nocheck: cache-read tempdir
                    picture,
                )
                self.assertEqual(self.sync("present", picture), ("KEPT", []))

    def test_the_builtin_icon_only_goes_over_an_icon_of_the_design(self):
        self.assertEqual(self.sync("absent", LOGO), ("KEPT", []))
        self.sync("present", LOGO)
        self.assertEqual(self.sync("absent", b"builtin")[0], "CONVERGED")
        self.assertEqual(self.sync("absent", b"builtin"), ("KEPT", []))

    def test_an_import_that_did_not_work_fails_and_is_tried_again(self):
        for says, fail in (
            ("Imported 0/1 icons", ""),
            (f"Could not read logo.png\n{DONE}", ""),
            (DONE, IMPORT),
            (DONE, PUBLISH),
        ):
            with self.subTest(says=says, fail=fail):
                done = self.run_script("present", LOGO, says, fail)
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(self.markers.exists())


if __name__ == "__main__":
    unittest.main()
