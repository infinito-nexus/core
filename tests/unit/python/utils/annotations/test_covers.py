# covers: utils/annotations/covers.py
"""Unit tests for the passledger ``covers:`` directive recogniser."""

from __future__ import annotations

import unittest

from utils.annotations.covers import (
    is_covers_directive,
    lines_without_covers,
    text_without_covers,
)


class TestIsCoversDirective(unittest.TestCase):
    def test_a_directive_in_any_comment_style_is_recognised(self) -> None:
        for line in (
            "# covers: utils/**",
            "  // covers: roles/web-app-foo/**",
            "{# covers: templates/** #}",
        ):
            with self.subTest(line=line):
                self.assertTrue(is_covers_directive(line))

    def test_prose_and_valueless_lines_are_not_directives(self) -> None:
        for line in (
            "# this test covers: the happy path",
            "# covers:",
            'path = "utils/covers.py"',
        ):
            with self.subTest(line=line):
                self.assertFalse(is_covers_directive(line))


class TestWithoutCovers(unittest.TestCase):
    TEXT = "# covers: a/b.py\nimport a\nx = 'a/b.py'\n"

    def test_lines_keep_their_numbers_and_drop_the_directive(self) -> None:
        self.assertEqual(
            list(lines_without_covers(self.TEXT)),
            [(2, "import a"), (3, "x = 'a/b.py'")],
        )

    def test_text_keeps_every_other_line(self) -> None:
        self.assertEqual(text_without_covers(self.TEXT), "import a\nx = 'a/b.py'")
