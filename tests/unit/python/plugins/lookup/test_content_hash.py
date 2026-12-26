# covers: ansible.cfg
import os
import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup.content_hash import LookupModule

SHEET = b"body{color:#000}"
CHANGED_SHEET = b"body{color:#001}"
BINARY = bytes(range(256))


class TestContentHash(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def _file(self, name, content, mtime):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        os.utime(path, (mtime, mtime))
        return str(path)

    def test_two_clones_made_at_different_times_answer_alike(self):
        first = self._file("first/file.css", SHEET, 1_000_000_000)
        second = self._file("second/file.css", SHEET, 1_700_000_000)
        self.assertEqual(LookupModule().run([first]), LookupModule().run([second]))

    def test_one_changed_byte_at_the_same_time_answers_differently(self):
        before = self._file("before.css", SHEET, 1_000_000_000)
        after = self._file("after.css", CHANGED_SHEET, 1_000_000_000)
        self.assertNotEqual(LookupModule().run([before]), LookupModule().run([after]))

    def test_every_path_gets_its_own_answer_in_order(self):
        sheet = self._file("file.css", SHEET, 1_000_000_000)
        image = self._file("logo.png", BINARY, 1_000_000_000)
        [first, second] = LookupModule().run([sheet, image])
        self.assertEqual(LookupModule().run([image, sheet]), [second, first])
        self.assertNotEqual(first, second)

    def test_the_answer_needs_no_escaping_in_an_address(self):
        image = self._file("logo.png", BINARY, 1_000_000_000)
        self.assertRegex(LookupModule().run([image])[0], r"\A[0-9a-f]{8}\Z")

    def test_a_missing_file_is_named_in_the_error(self):
        missing = self.root / "nope.css"
        with self.assertRaisesRegex(AnsibleError, "file does not exist: .*nope.css"):
            LookupModule().run([str(missing)])

    def test_a_folder_answers_alike_in_two_clones(self):
        self._file("first/js/inner/sky.js", SHEET, 1_000_000_000)
        self._file("second/js/inner/sky.js", SHEET, 1_700_000_000)
        [first, second] = LookupModule().run(
            [str(self.root / "first"), str(self.root / "second")]
        )
        self.assertEqual(first, second)

    def test_a_folder_follows_every_file_below_it(self):
        folder = str(self.root / "js")
        self._file("js/main.js", SHEET, 1_000_000_000)
        self._file("js/inner/sky.js", SHEET, 1_000_000_000)
        answers = [LookupModule().run([folder])]
        self._file("js/inner/sky.js", CHANGED_SHEET, 1_000_000_000)
        answers.append(LookupModule().run([folder]))
        (self.root / "js/inner/sky.js").rename(self.root / "js/inner/moon.js")
        answers.append(LookupModule().run([folder]))
        self.assertEqual(len({answer for [answer] in answers}), 3)

    def test_a_folder_without_a_file_is_named_in_the_error(self):
        (self.root / "empty/inner").mkdir(parents=True)
        with self.assertRaisesRegex(AnsibleError, "no file in folder: .*empty"):
            LookupModule().run([str(self.root / "empty")])


if __name__ == "__main__":
    unittest.main()
