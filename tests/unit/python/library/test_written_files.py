# covers: library/written_files.py utils/kubernetes/folder.py
from __future__ import annotations

import base64
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from utils.kubernetes import folder

from . import PROJECT_ROOT

sys.modules.setdefault("ansible.module_utils.kubernetes.folder", folder)
_SPEC = importlib.util.spec_from_file_location(
    "library_written_files", str(PROJECT_ROOT / "library" / "written_files.py")
)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

LIMIT = 1000


class TestSurvey(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name, "app")
        self.root.mkdir()
        self.outside = Path(scratch.name, "outside")
        self.outside.mkdir()
        (self.outside / "key").write_text("not of the deploy")

    def survey(self, path: Path, *below: Path) -> dict | None:
        return _MOD.survey(path, LIMIT, [str(item) for item in below or (self.root,)])

    def test_a_folder_returns_every_file_below_it(self) -> None:
        (self.root / "sub").mkdir()
        (self.root / "app.conf").write_bytes(b"\x00\xff")
        script = self.root / "sub" / "start.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        files = self.survey(self.root)
        self.assertEqual({"app.conf", "sub/start.sh"}, set(files))
        self.assertEqual(b"\x00\xff", base64.b64decode(files["app.conf"]["content"]))
        self.assertFalse(files["app.conf"]["executable"])
        self.assertTrue(files["sub/start.sh"]["executable"])

    def test_a_file_has_the_empty_path(self) -> None:
        path = self.root / "app.conf"
        path.write_text("listen 80")
        self.assertEqual({""}, set(self.survey(path)))

    def test_an_empty_folder_exists_and_a_missing_path_does_not(self) -> None:
        self.assertEqual({}, self.survey(self.root))
        self.assertIsNone(self.survey(self.root / "missing"))

    def test_a_folder_above_the_limit_is_refused(self) -> None:
        for name in ("one", "two"):
            (self.root / name).write_bytes(b"x" * 600)
        with self.assertRaisesRegex(ValueError, "it needs a volume"):
            self.survey(self.root)

    def test_a_link_to_a_file_is_read(self) -> None:
        (self.root / "real.pem").write_text("key")
        (self.root / "live.pem").symlink_to("real.pem")
        files = self.survey(self.root)
        self.assertEqual(files["real.pem"], files["live.pem"])

    def test_a_link_to_a_folder_is_refused(self) -> None:
        (self.root / "real").mkdir()
        (self.root / "link").symlink_to("real")
        with self.assertRaisesRegex(ValueError, "link is neither a file nor a folder"):
            self.survey(self.root)

    def test_a_path_that_leads_out_counts_as_missing(self) -> None:
        (self.root / "file").symlink_to(self.outside / "key")
        (self.root / "folder").symlink_to(self.outside)
        (self.root / "sub").mkdir()
        for path in (
            str(self.outside / "key"),
            "../outside/key",
            "file",
            "folder",
            "folder/key",
            "folder/../outside/key",
        ):
            with self.subTest(path):
                self.assertTrue((self.root / path).exists())
                self.assertIsNone(self.survey(self.root / path))
        self.assertEqual({}, self.survey(self.root / "sub/../sub"))

    def test_a_link_in_a_folder_that_leads_out_is_named(self) -> None:
        (self.root / "app.conf").write_text("listen 80")
        (self.root / "app.key").symlink_to(self.outside / "key")
        with self.assertRaisesRegex(ValueError, r"app\.key leads out of the folders"):
            self.survey(self.root)

    def test_a_link_from_one_named_folder_into_another_is_read(self) -> None:
        (self.root / "live.pem").symlink_to(self.outside / "key")
        files = self.survey(self.root / "live.pem", self.root, self.outside)
        self.assertEqual(b"not of the deploy", base64.b64decode(files[""]["content"]))

    def test_a_named_folder_may_be_a_link_itself(self) -> None:
        (self.root / "app.conf").write_text("listen 80")
        link = self.root.with_name("link")
        link.symlink_to(self.root)
        self.assertEqual({""}, set(self.survey(link / "app.conf", link)))


if __name__ == "__main__":
    unittest.main()
