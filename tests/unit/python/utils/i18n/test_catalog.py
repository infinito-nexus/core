# covers: group_vars/all/00_general.yml meta/languages.yml roles/**
import errno
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.i18n.catalog import (
    build_template,
    merge,
    new_catalog,
    read_catalog,
    render,
    translations,
    write_catalog,
)
from utils.i18n.translate import pending
from utils.software import SOFTWARE_LICENSE


class TestBuildTemplate(unittest.TestCase):
    def test_a_message_that_is_only_a_name_never_enters_the_template(self) -> None:
        template = build_template(
            [("a", "Mastodon"), ("b", "Mastodon is a federated network.")], "core"
        )

        self.assertEqual(
            [message.id for message in template if message.id],
            ["Mastodon is a federated network."],
            "core never passes through sphinx, so without this the docs domain "
            "withholds a name its own catalog still carries",
        )

    def test_a_message_without_a_word_never_enters_the_template(self) -> None:
        template = build_template([("a", "`x`"), ("b", "Real prose.")], "core")

        self.assertEqual(
            [message.id for message in template if message.id], ["Real prose."]
        )


class TestMerge(unittest.TestCase):
    def test_changed_source_comes_back_empty_for_the_translator(self):
        catalog = merge(build_template([("a", "Hello world")], "core"), None, "de")
        catalog.get("Hello world", context="a").string = "Hallo Welt"

        merged = merge(build_template([("a", "Hello world!")], "core"), catalog, "de")

        message = merged.get("Hello world!", context="a")
        self.assertFalse(message.string)
        self.assertFalse(message.fuzzy)
        self.assertEqual(
            [m.id for m in pending(merged)],
            ["Hello world!"],
            "carrying the old translation over would cost a quadratic search for "
            "a value pending() hands straight back to the translator",
        )

    def test_removed_source_disappears(self):
        catalog = merge(
            build_template([("a", "Keep"), ("b", "Drop")], "core"), None, "de"
        )
        catalog.get("Drop", context="b").string = "Weg"

        merged = merge(build_template([("a", "Keep")], "core"), catalog, "de")

        self.assertIsNone(merged.get("Drop", context="b"))
        self.assertEqual(len(merged), 1)

    def test_same_text_in_two_contexts_stays_two_entries(self):
        catalog = merge(
            build_template(
                [("role:x:description", "Wiki"), ("menu:Wiki:title", "Wiki")], "core"
            ),
            None,
            "de",
        )

        self.assertEqual(len(catalog), 2)


class TestWrite(unittest.TestCase):
    def test_rewriting_unchanged_catalog_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "de" / "LC_MESSAGES" / "core.po"
            template = build_template([("a", "Hello"), ("b", "World")], "core")

            self.assertTrue(write_catalog(path, merge(template, None, "de")))
            with path.open("rb") as handle:
                first = handle.read()
            self.assertFalse(
                write_catalog(path, merge(template, read_catalog(path), "de"))
            )

            with path.open("rb") as handle:
                self.assertEqual(handle.read(), first)

    def test_a_failed_write_leaves_neither_staging_file_nor_damage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "de" / "LC_MESSAGES" / "core.po"
            template = build_template([("a", "Hello"), ("b", "World")], "core")
            write_catalog(path, merge(template, None, "de"))
            with path.open("rb") as handle:
                before = handle.read()
            grown = build_template([("a", "Hello"), ("c", "Again")], "core")

            def full_disk(target, data):
                with target.open("wb") as handle:
                    handle.write(data[:8])
                raise OSError(errno.ENOSPC, "No space left on device")

            with (
                unittest.mock.patch.object(
                    Path, "write_bytes", autospec=True, side_effect=full_disk
                ),
                self.assertRaises(OSError),
            ):
                write_catalog(path, merge(grown, read_catalog(path), "de"))

            self.assertEqual(
                sorted(entry.name for entry in path.parent.iterdir()), ["core.po"]
            )
            with path.open("rb") as handle:
                self.assertEqual(handle.read(), before)


class TestTranslations(unittest.TestCase):
    def test_every_written_catalog_names_the_author_and_no_placeholder(self):
        old_header = (
            "# German translations for infinito-nexus.\n"
            "# Copyright (C) 2026 ORGANIZATION\n"
            "# FIRST AUTHOR <EMAIL@ADDRESS>, 2026.\n"
            "#\n"
            'msgid ""\n'
            'msgstr ""\n'
            '"Report-Msgid-Bugs-To: EMAIL@ADDRESS\\n"\n'
            '"Last-Translator: FULL NAME <EMAIL@ADDRESS>\\n"\n'
            '"Language-Team: de <LL@li.org>\\n"\n'
            '"Language: de\\n"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "core.po"
            path.write_text(old_header, encoding="utf-8")
            write_catalog(path, read_catalog(path))
            text = path.read_text()  # nocheck: cache-read  written by this test

        for expected in (
            "Kevin Veen-Birkenbach <kevinveenbirkenbach@infinito.nexus>",
            "https://infinito.nexus",
            "Report-Msgid-Bugs-To: contact@infinito.nexus",
            "# This file is distributed under the Infinito.Nexus Community License (Non-Commercial).",
        ):
            self.assertIn(expected, text)
        for placeholder in (
            "ORGANIZATION",
            "FIRST AUTHOR",
            "EMAIL@ADDRESS",
            "FULL NAME",
            "LL@li.org",
        ):
            self.assertNotIn(placeholder, text)

    def test_only_final_translations_are_usable(self):
        catalog = merge(
            build_template([("a", "Done"), ("b", "Fuzzy"), ("c", "Empty")], "core"),
            None,
            "de",
        )
        catalog.get("Done", context="a").string = "Fertig"
        fuzzy = catalog.get("Fuzzy", context="b")
        fuzzy.string = "Unscharf"
        fuzzy.flags.add("fuzzy")

        self.assertEqual(translations(catalog), {("a", "Done"): "Fertig"})


class TestRenderHeader(unittest.TestCase):
    def test_a_role_catalog_defers_to_the_licence_of_its_repository(self):
        rendered = render(new_catalog("team", "de")).decode("utf-8")

        self.assertNotIn(SOFTWARE_LICENSE, rendered)
        self.assertIn("licence of the repository that holds it", rendered)

    def test_a_core_catalog_names_the_core_licence(self):
        rendered = render(new_catalog("core", "de")).decode("utf-8")

        self.assertIn(SOFTWARE_LICENSE, rendered)


if __name__ == "__main__":
    unittest.main()
