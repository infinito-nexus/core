# covers: cli/console/ls.py
import unittest

from cli.console import ls


class TestTruncate(unittest.TestCase):
    def test_short_passthrough(self):
        self.assertEqual(ls.truncate("short", 30), "short")

    def test_exact_limit_passthrough(self):
        text = "x" * 30
        self.assertEqual(ls.truncate(text, 30), text)

    def test_over_limit_uses_ellipsis(self):
        text = "x" * 50
        out = ls.truncate(text, 30)
        self.assertEqual(len(out), 30)
        self.assertTrue(out.endswith("…"))


if __name__ == "__main__":
    unittest.main()
