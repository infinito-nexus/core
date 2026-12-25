# covers: utils/github/markdown.py
from __future__ import annotations

import unittest

from utils.github.markdown import code_span


class TestCodeSpan(unittest.TestCase):
    def test_plain_text_sits_between_single_backticks(self):
        self.assertEqual(code_span("feature/x"), "` feature/x `")

    def test_the_fence_is_longer_than_every_run_of_backticks_inside(self):
        self.assertEqual(code_span("a`b```c`"), "```` a`b```c` ````")

    def test_a_line_break_cannot_end_the_span(self):
        self.assertEqual(code_span("a\n\n@b\r"), "` a\ufffd\ufffd@b\ufffd `")

    def test_a_character_that_reorders_text_is_shown_as_replaced(self):
        self.assertEqual(code_span("a\u202eb"), "` a\ufffdb `")


if __name__ == "__main__":
    unittest.main()
