from __future__ import annotations

import unittest

from cli.administration.roles import declaration
from cli.administration.roles import manifest as manifest_module
from utils.cache.files import read_text


class TestManifestReusesTheSourceParser(unittest.TestCase):
    def test_the_046_checks_are_imported_not_restated(self):
        for name in ("parse_source", "entity_collisions", "embeds_credentials"):
            with self.subTest(name=name):
                self.assertIs(
                    getattr(manifest_module, name), getattr(declaration, name)
                )
        source = read_text(str(manifest_module.__file__))
        for fragment in (
            "is not a source field",
            "holds a Jinja expression",
            "core never renames a role",
            "collides with the in-tree role",
            "embeds credentials",
        ):
            with self.subTest(fragment=fragment):
                self.assertNotIn(fragment, source)


if __name__ == "__main__":
    unittest.main()
