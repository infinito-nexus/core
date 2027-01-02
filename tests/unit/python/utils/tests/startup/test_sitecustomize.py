# covers: utils/tests/startup/sitecustomize.py
"""A source in a zip file is compiled once and still names its own path."""

from __future__ import annotations

import importlib.util
import marshal
import os
import unittest
import unittest.mock
import zipimport
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache import PROJECT_ROOT

STARTUP = PROJECT_ROOT / "utils" / "tests" / "startup" / "sitecustomize.py"
SOURCE = b"def answer():\n    return 42\n"


class TestCompileOnce(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(
            unittest.mock.patch.dict(
                os.environ, {"MODULE_CODE_FOLDER": str(self.folder)}
            )
        )
        self.compile = self.enterContext(
            unittest.mock.patch.object(
                zipimport, "_compile_source", wraps=zipimport._compile_source
            )
        )

    def start(self) -> None:
        spec = importlib.util.spec_from_file_location("startup_under_test", STARTUP)
        spec.loader.exec_module(importlib.util.module_from_spec(spec))

    def answer(self, pathname: str, source: bytes) -> tuple[int, set[str]]:
        code = zipimport._compile_source(pathname, source)
        found: dict = {}
        exec(code, found)
        return found["answer"](), {
            code.co_filename,
            found["answer"].__code__.co_filename,
        }

    def test_the_second_task_loads_what_the_first_one_compiled(self) -> None:
        self.start()
        self.assertEqual(
            (42, {"/first.zip/a.py"}), self.answer("/first.zip/a.py", SOURCE)
        )
        self.assertEqual(
            (42, {"/second.zip/a.py"}), self.answer("/second.zip/a.py", SOURCE)
        )
        self.assertEqual(1, self.compile.call_count)

    def test_another_source_is_compiled(self) -> None:
        self.start()
        self.answer("/first.zip/a.py", SOURCE)
        self.assertEqual(
            (43, {"/first.zip/a.py"}),
            self.answer("/first.zip/a.py", SOURCE.replace(b"42", b"43")),
        )
        self.assertEqual(2, self.compile.call_count)

    def test_a_broken_entry_is_compiled_and_replaced(self) -> None:
        self.start()
        self.answer("/first.zip/a.py", SOURCE)
        (entry,) = self.folder.iterdir()
        whole = marshal.dumps(compile(SOURCE, "a.py", "exec"))
        for content in (b"", whole[:20], b"no code"):
            with self.subTest(content=content):
                self.compile.reset_mock()
                entry.write_bytes(content)
                self.assertEqual(42, self.answer("/first.zip/a.py", SOURCE)[0])
                self.assertEqual(42, self.answer("/first.zip/a.py", SOURCE)[0])
                self.assertEqual(1, self.compile.call_count)

    def test_a_folder_that_is_gone_stops_nobody(self) -> None:
        self.start()
        self.folder.rmdir()
        self.assertEqual(42, self.answer("/first.zip/a.py", SOURCE)[0])
        self.folder.mkdir()

    def test_without_a_folder_nothing_changes(self) -> None:
        del os.environ["MODULE_CODE_FOLDER"]
        self.start()
        self.assertIs(self.compile, zipimport._compile_source)


if __name__ == "__main__":
    unittest.main()
