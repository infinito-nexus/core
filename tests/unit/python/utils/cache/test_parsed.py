# covers: utils/cache/parsed.py
"""Unit tests for the parsed YAML the processes of a test run share."""

from __future__ import annotations

import os
import pickle
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache import parsed

DOCS = [{"services": {"a": {"enabled": True}}}, None]


class TestSharedDocs(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        roles = self.root / "roles"
        self.enterContext(unittest.mock.patch.object(parsed, "ROLES_DIR", roles))
        self.enterContext(
            unittest.mock.patch.dict(os.environ, {parsed.FOLDER: str(self.folder)})
        )
        self.signature = (str(self.root / "roles" / "a.yml"), 7, 11)
        self.parse = unittest.mock.Mock(return_value=DOCS)

    def shared(self, signature: tuple[str, int, int], loader: str) -> list:
        return parsed.shared_docs(signature, loader, self.parse)

    def test_the_second_process_reads_what_the_first_one_parsed(self) -> None:
        self.assertEqual(DOCS, self.shared(self.signature, "Loader"))
        self.assertEqual(DOCS, self.shared(self.signature, "Loader"))
        self.parse.assert_called_once_with()

    def test_another_content_or_loader_is_parsed_again(self) -> None:
        path, modified, size = self.signature
        self.shared(self.signature, "Loader")
        for signature, loader in (
            ((path, modified + 1, size), "Loader"),
            ((path, modified, size + 1), "Loader"),
            ((f"{path}.j2", modified, size), "Loader"),
            (self.signature, "OtherLoader"),
        ):
            with self.subTest(signature=signature, loader=loader):
                self.parse.reset_mock()
                self.shared(signature, loader)
                self.parse.assert_called_once_with()

    def test_an_inventory_reaches_no_disk(self) -> None:
        for path in (
            "/tmp/inventory/host_vars/a.yml",
            f"{self.root}/inventories/production/host_vars/a.yml",
            f"{self.root}/roles-of-another/a.yml",
        ):
            with self.subTest(path=path):
                self.shared((path, 7, 11), "Loader")
                self.assertEqual([], list(self.folder.iterdir()))

    def test_without_a_folder_every_process_parses(self) -> None:
        del os.environ[parsed.FOLDER]
        self.shared(self.signature, "Loader")
        self.shared(self.signature, "Loader")
        self.assertEqual(2, self.parse.call_count)
        self.assertEqual([], list(self.folder.iterdir()))

    def test_a_broken_entry_is_parsed_and_replaced(self) -> None:
        self.shared(self.signature, "Loader")
        (entry,) = self.folder.iterdir()
        for content in (b"", pickle.dumps(DOCS)[:-4], b"no pickle"):
            with self.subTest(content=content):
                self.parse.reset_mock()
                entry.write_bytes(content)
                self.assertEqual(DOCS, self.shared(self.signature, "Loader"))
                self.assertEqual(DOCS, self.shared(self.signature, "Loader"))
                self.parse.assert_called_once_with()

    def test_a_value_that_cannot_be_stored_is_still_returned(self) -> None:
        docs = [lambda: None]
        self.parse.return_value = docs
        self.assertIs(docs, self.shared(self.signature, "Loader"))
        self.assertEqual([], list(self.folder.iterdir()))

    def test_a_folder_that_is_gone_stops_nobody(self) -> None:
        self.folder.rmdir()
        self.assertEqual(DOCS, self.shared(self.signature, "Loader"))
        self.folder.mkdir()


if __name__ == "__main__":
    unittest.main()
