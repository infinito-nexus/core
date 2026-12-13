import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SKILLS = PROJECT_ROOT / "agents" / "skills"
TEMPLATES = (
    SKILLS / "i8-release-article" / "templates" / "banner.svg",
    SKILLS / "i8-release-instagram" / "templates" / "instagram.svg",
)
COLOUR_LITERAL = re.compile(r'="#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?"')


class TestTemplatesUseTheTheme(unittest.TestCase):
    def test_templates_carry_no_colour_literal(self) -> None:
        for template in TEMPLATES:
            with self.subTest(template=template.name):
                self.assertEqual(COLOUR_LITERAL.findall(read_text(str(template))), [])


if __name__ == "__main__":
    unittest.main()
