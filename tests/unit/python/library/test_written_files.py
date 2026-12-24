# covers: library/written_files.py
from __future__ import annotations

import base64
import importlib.util
import tempfile
import unittest
from pathlib import Path

from . import PROJECT_ROOT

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
        self.root = Path(scratch.name)

    def test_a_folder_returns_every_file_below_it(self) -> None:
        (self.root / "sub").mkdir()
        (self.root / "app.conf").write_bytes(b"\x00\xff")
        script = self.root / "sub" / "start.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        files = _MOD.survey(self.root, LIMIT)
        self.assertEqual({"app.conf", "sub/start.sh"}, set(files))
        self.assertEqual(b"\x00\xff", base64.b64decode(files["app.conf"]["content"]))
        self.assertFalse(files["app.conf"]["executable"])
        self.assertTrue(files["sub/start.sh"]["executable"])

    def test_a_file_has_the_empty_path(self) -> None:
        path = self.root / "app.conf"
        path.write_text("listen 80")
        self.assertEqual({""}, set(_MOD.survey(path, LIMIT)))

    def test_an_empty_folder_exists_and_a_missing_path_does_not(self) -> None:
        self.assertEqual({}, _MOD.survey(self.root, LIMIT))
        self.assertIsNone(_MOD.survey(self.root / "missing", LIMIT))

    def test_a_folder_above_the_limit_is_refused(self) -> None:
        for name in ("one", "two"):
            (self.root / name).write_bytes(b"x" * 600)
        with self.assertRaisesRegex(ValueError, "it needs a volume"):
            _MOD.survey(self.root, LIMIT)

    def test_a_link_to_a_file_is_read(self) -> None:
        (self.root / "real.pem").write_text("key")
        (self.root / "live.pem").symlink_to("real.pem")
        files = _MOD.survey(self.root, LIMIT)
        self.assertEqual(files["real.pem"], files["live.pem"])

    def test_a_link_to_a_folder_is_refused(self) -> None:
        (self.root / "real").mkdir()
        (self.root / "link").symlink_to("real")
        with self.assertRaisesRegex(ValueError, "link is neither a file nor a folder"):
            _MOD.survey(self.root, LIMIT)


if __name__ == "__main__":
    unittest.main()
