import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.i18n.extract import docs_sources
from utils.roles.mapping import ROLE_FILE_META_MAIN

_unit = importlib.import_module("tests.unit.python.utils.i18n.test_extract")

_write = _unit._write


class TestDocsSources(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_paragraph_is_found_across_its_line_breaks_and_markup(self):
        _write(self.root, "docs/backup.md", "The backup keeps `seven`\n  copies.\n")
        _write(self.root, "docs/other.md", "Something else entirely.\n")

        found = docs_sources(self.root, "The backup keeps ``seven`` copies.")

        self.assertEqual(found, ["docs/backup.md"])

    def test_a_generated_role_page_names_the_meta_file_it_was_built_from(self):
        _write(
            self.root,
            f"roles/web-app-wiki/{ROLE_FILE_META_MAIN}",
            "galaxy_info:\n  description: >-\n    A wiki for\n    teams\n",
        )

        found = docs_sources(self.root, "**Description:** A wiki for teams")

        self.assertEqual(found, [f"roles/web-app-wiki/{ROLE_FILE_META_MAIN}"])

    def test_a_rendered_template_is_found_by_the_prose_around_its_spans(self):
        _write(
            self.root,
            "templates/roles/README.md.j2.tmpl",
            "Deploy {{ application_name }} onto the local stack in one step.\n",
        )

        found = docs_sources(
            self.root, "Deploy `web-app-wiki` onto the local stack in one step."
        )

        self.assertEqual(found, ["templates/roles/README.md.j2.tmpl"])

    def test_a_catalog_is_never_a_source(self):
        _write(
            self.root,
            "locale/de/LC_MESSAGES/docs.po",
            'msgid "The backup keeps seven copies."\n',
        )

        self.assertEqual(docs_sources(self.root, "The backup keeps seven copies."), [])

    def test_a_word_is_not_found_inside_a_longer_one(self):
        _write(self.root, "docs/backup.md", "The backups keep seven copies.\n")

        self.assertEqual(docs_sources(self.root, "backup keep seven copies"), [])


if __name__ == "__main__":
    unittest.main()
