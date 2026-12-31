# covers: utils/i18n/catalog.py utils/i18n/marked.py
"""Unit tests for `utils.i18n.marked` (the marked entries of a catalog)."""

from __future__ import annotations

import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from babel.messages.catalog import Catalog

from utils.i18n import marked
from utils.i18n.catalog import (
    is_machine_translation,
    machine_translation,
    read_catalog,
    write_catalog,
)

HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=utf-8\\n"\n\n'
MARK = "# translated-by: engine\n"


def _noted(message: str, string: str, comments: str, context: str) -> str:
    return f"{comments}{context}msgid {message}\nmsgstr {string}\n\n"


def _entry(message: str, string: str) -> str:
    return _noted(message, string, comments=MARK, context="")


def _oracle(path: Path) -> list[tuple]:
    return [
        (message.context, message.id, message.string)
        for message in read_catalog(path)
        if message.id
        and any(is_machine_translation(c) for c in message.user_comments or [])
    ]


class TestMachineTranslations(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "docs.po"

    def _read(self, content: str | bytes) -> tuple[list[tuple], bool]:
        """
        Returns:
            the entries, and whether babel had to be asked for them.
        """
        raw = content.encode() if isinstance(content, str) else content
        self.path.write_bytes(raw)
        with unittest.mock.patch.object(
            marked, "read_catalog", wraps=read_catalog
        ) as babel:
            entries = marked.machine_translations(self.path)
        self.assertEqual(_oracle(self.path), entries)
        return entries, babel.called

    def test_only_marked_entries_come_back(self):
        entries, asked = self._read(
            HEADER
            + _entry('"One"', '"Eins"')
            + _noted('"Two"', '"Zwei"', comments="", context="")
            + _noted('"Three"', '"Drei"', comments="# by hand\n", context="")
            + _entry('"Four"', '""')
        )
        self.assertEqual([(None, "One", "Eins"), (None, "Four", "")], entries)
        self.assertFalse(asked)

    def test_the_canonical_forms_need_no_babel(self):
        cases = {
            "context": _noted('"a"', '"b"', comments=MARK, context='msgctxt "ctx"\n'),
            "same id in two contexts": _entry('"a"', '"b"')
            + _noted('"a"', '"c"', comments=MARK, context='msgctxt "ctx"\n'),
            "wrapped": _entry('""\n"a\\n"\n"b"', '""\n"c\\n"\n"d"'),
            "escapes": _entry('"\\"q\\" \\\\n \\t"', '"\\\\ \\"z\\""'),
            "more comments": _noted(
                '"a"', '"b"', comments=f"#: x.py:1\n{MARK}#. y\n", context=""
            ),
            "mark without a space": _noted(
                '"a"', '"b"', comments=f"#{MARK[2:]}", context=""
            ),
            "mark after a tab": _noted(
                '"a"', '"b"', comments=f"#\t{MARK[2:]}", context=""
            ),
            "mark in a location": _noted(
                '"a"', '"b"', comments=f"#: {MARK[2:]}", context=""
            ),
            "mark inside a comment": _noted(
                '"a"', '"b"', comments=f"# no {MARK[2:]}", context=""
            ),
            "mark in the text": _noted(
                '"# translated-by: x"', '"b"', comments="", context=""
            ),
            "line separator": _entry('"a\u2028b"', '"c\x85d"'),
        }
        for name, body in cases.items():
            with self.subTest(name):
                _entries, asked = self._read(HEADER + body)
                self.assertFalse(asked)

    def test_every_other_form_is_left_to_babel(self):
        entry = _entry('"a"', '"b"')
        cases = {
            "no header": entry,
            "foreign charset": HEADER.replace("utf-8", "iso-8859-1").encode("latin-1")
            + _entry('"a"', '"\u00e4"').encode("latin-1"),
            "foreign charset that decodes as UTF-8": HEADER.replace(
                "utf-8", "iso-8859-1"
            )
            + _entry('"a"', '"\u00e4"'),
            "foreign charset behind a header naming UTF-8": HEADER.replace(
                "utf-8", "iso-8859-1"
            ).replace('"Content', '"X-Note: charset=utf-8\\n"\n"Content')
            + _entry('"a"', '"\u00e4"'),
            "obsolete entry": HEADER + entry + '#~ msgid "x"\n#~ msgstr "y"\n',
            "marked obsolete entry": HEADER + f'{MARK}#~ msgid "x"\n#~ msgstr "y"\n',
            "plural": HEADER
            + f'{MARK}msgid "a"\nmsgid_plural "b"\nmsgstr[0] "c"\nmsgstr[1] "d"\n',
            "repeated id": HEADER + entry + _entry('"a"', '"c"'),
            "repeated header": HEADER + entry + HEADER,
            "no newline at the end": HEADER + entry.rstrip("\n"),
            "windows newlines": (HEADER + entry).replace("\n", "\r\n"),
            "indented": HEADER + entry.replace("msgstr", "  msgstr"),
            "comment inside an entry": HEADER + f'msgid "a"\n{MARK}msgstr "b"\n',
            "blank line inside an entry": HEADER
            + entry.replace("\nmsgstr", "\n\nmsgstr"),
            "trailing comment": HEADER + entry + MARK,
            "text after the quote": HEADER + entry.replace('"b"', '"b" x'),
        }
        for name, content in cases.items():
            with self.subTest(name):
                _entries, asked = self._read(content)
                self.assertTrue(asked)

    def test_a_header_that_matches_only_in_part_is_left_to_babel(self):
        split = '"Plural-Forms: nplurals="\n"2; plural=(n != 1);\\n"'
        for name, end in (("blank", " \n"), ("end of file", "")):
            with self.subTest(name):
                header = HEADER.rstrip("\n") + "\n" + split + end
                _entries, asked = self._read(header)
                self.assertTrue(asked)

    def test_a_header_babel_rejects_raises(self):
        for line in (
            "Plural-Forms: nplurals=x; plural=n;",
            "PO-Revision-Date: yesterday",
        ):
            with self.subTest(line):
                header = HEADER.replace('"Content', f'"{line}\\n"\n"Content')
                self.path.write_text(header + _entry('"a"', '"b"'), encoding="utf-8")
                with self.assertRaises(ValueError) as expected:
                    read_catalog(self.path)
                with self.assertRaises(type(expected.exception)):
                    marked.machine_translations(self.path)

    def test_a_conflict_marker_is_left_to_babel(self):
        _entries, asked = self._read(
            HEADER + "#-#-#-#-#  x  #-#-#-#-#\n" + _entry('"a"', '"b"')
        )
        self.assertTrue(asked)

    def test_what_write_catalog_writes_is_canonical(self):
        catalog = Catalog(locale="de", charset="utf-8")
        catalog.add("plain", "schlicht")
        catalog.add(
            'a "quoted"\nline\t\\',
            "eine\nzweite",
            user_comments=[machine_translation("x")],
        )
        catalog.add(
            "a", "b", context="ctx", user_comments=["note", machine_translation()]
        )
        write_catalog(self.path, catalog)
        written = self.path.read_bytes()  # nocheck: cache-read written above
        entries, asked = self._read(written)
        self.assertEqual(
            {(None, 'a "quoted"\nline\t\\', "eine\nzweite"), ("ctx", "a", "b")},
            set(entries),
        )
        self.assertFalse(asked)


if __name__ == "__main__":
    unittest.main()
