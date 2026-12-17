# covers: cli/contributing/changelog/extract/contributors.py
import unittest

from cli.contributing.changelog.extract.contributors import is_bot, login_of

AUTHOR = ("Ada Author", "ada@example.invalid")
DEPENDABOT = ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com")


class TestIdentities(unittest.TestCase):
    def test_bots_and_assistants_are_bots(self) -> None:
        self.assertTrue(is_bot(*DEPENDABOT))
        self.assertTrue(is_bot("Claude Opus 5.5", "noreply@anthropic.com"))
        self.assertFalse(is_bot(*AUTHOR))

    def test_a_noreply_email_names_its_login(self) -> None:
        self.assertEqual(login_of("42+bobb@users.noreply.github.com", {}), "bobb")
        self.assertIsNone(login_of("carol@example.invalid", {}))


if __name__ == "__main__":
    unittest.main()
