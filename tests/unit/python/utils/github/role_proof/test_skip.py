# covers: utils/github/role_proof/skip.py
from __future__ import annotations

import unittest

from utils.github.role_proof.skip import public_line, skip_line


class TestSkipLine(unittest.TestCase):
    def test_the_marks_of_all_tests_read_alike(self):
        for line in (
            "SKIP: no NFS here",
            "[SKIP] no NFS here",
            "⏭️ SKIPPED: no NFS here",
            "OK/SKIP no NFS here",
            "SKIP:no NFS here",
        ):
            with self.subTest(line):
                self.assertEqual(skip_line(line), "SKIP no NFS here")

    def test_only_a_line_that_starts_with_the_mark_is_a_skip(self):
        for line in ("", "nothing to SKIP", "SKIPS two", "SKIP_LDAP=1", "skip me"):
            with self.subTest(line):
                self.assertIsNone(skip_line(line))

    def test_prose_and_role_names_survive(self):
        for text in (
            "web-app-mailu is not co-deployed; nothing to migrate.",
            "no root or no btrfs tooling; the conversion needs both",
            "svc-bkp-volume-2-local only runs (once) in pass 1, on the host's side",
        ):
            with self.subTest(text):
                self.assertEqual(skip_line(f"SKIP: {text}"), f"SKIP {text}")

    def test_a_word_that_could_be_a_secret_or_an_address_goes_as_a_whole(self):
        for word in (
            "key_1a2B3c4D",
            "key-one-api03-Zm9vYmFy",
            "$2b$12$abcdefghijkl.mnopqrstuv",
            "aGVsbG8gd29y+bGQgaGVs/bG8gd29ybGQ=",
            "correcthorsebatterystaple",
            "correct-horse-battery-staple",
            "hunter2",
            "p@ssword",
            "5f4dcc3b5aa765d61d8327deb882cf99",
            "4111-1111-1111-1111",
            "https://evil.test/login",
            "evil.test",
            "\u0664\u0665\u0666",
            "\u0430dmin",
        ):
            with self.subTest(word):
                self.assertEqual(
                    skip_line(f"SKIP: login {word} refused"), "SKIP login ... refused"
                )

    def test_nothing_that_means_something_in_markdown_is_left(self):
        for attack in (
            "SKIP: a | ✅ passed |",
            "SKIP: `</td></table><h1>merged</h1>`",
            "SKIP: ![x](https://evil.test/a.png) [click](javascript:alert(1))",
            "SKIP: @someone please approve #1 GH-1",
            "SKIP: <!-- infinito-nexus:role-proof -->",
            "SKIP: \\` \\| &lt;b&gt; &#124;",
            "SKIP: a\u2028b\u202ec\x00d\u200be",
        ):
            with self.subTest(attack):
                self.assertRegex(skip_line(attack), r"^SKIP[A-Za-z0-9 .,:;/'()_-]*$")

    def test_its_own_answer_stays_as_it_is(self):
        for line in (
            "SKIP",
            "SKIP: hunter2 is wrong",
            "SKIP ... ... a",
            "SKIP: [a] (b) `c` {d}: e",
            "SKIP " + "word " * 100,
        ):
            with self.subTest(line[:20]):
                once = skip_line(line)
                self.assertEqual(skip_line(once), once)
                cut = public_line(once, frozenset({"SKIP", "a", "is"}))
                self.assertEqual(skip_line(cut), cut)

    def test_an_endless_line_is_cut(self):
        self.assertLess(len(skip_line("SKIP: " + "word " * 10_000)), 700)


if __name__ == "__main__":
    unittest.main()
