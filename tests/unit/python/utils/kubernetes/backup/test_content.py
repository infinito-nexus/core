# covers: utils/kubernetes/backup/content.py
from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.kubernetes.backup import content


class TestPacked(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def names(self) -> list[str]:
        stream = b"".join(content._packed(self.folder))
        with tarfile.open(fileobj=io.BytesIO(stream)) as pack:
            return pack.getnames()

    def test_a_folder_follows_its_content(self) -> None:
        inner = self.folder / "outer" / "inner"
        inner.mkdir(parents=True)
        (inner / "file").touch()
        (self.folder / "outer" / "beside").touch()
        names = self.names()
        for folder in ("./outer", "./outer/inner"):
            with self.subTest(folder=folder):
                last = max(
                    number
                    for number, name in enumerate(names)
                    if name.startswith(f"{folder}/")
                )
                self.assertGreater(names.index(folder), last)

    def test_every_name_travels_once(self) -> None:
        (self.folder / "folder").mkdir()
        (self.folder / "to-folder").symlink_to("folder")
        for name in ("--help", "two\nlines", "sp ace", "ä", ".hidden"):
            (self.folder / name).touch()
        self.assertEqual(
            sorted(self.names()),
            sorted(f"./{path.name}" for path in self.folder.iterdir()),
        )

    def test_an_empty_folder_is_an_empty_archive(self) -> None:
        self.assertEqual(self.names(), [])


if __name__ == "__main__":
    unittest.main()
