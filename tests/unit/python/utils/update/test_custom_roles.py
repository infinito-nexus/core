from __future__ import annotations

import unittest

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text


class TestCustomRolesDocumentation(unittest.TestCase):
    def test_deploy_md_and_the_update_readme_document_the_manifest(self):
        documents = {
            PROJECT_ROOT / "docs" / "administration" / "deploy.md": (
                "meta/custom_roles.yml",
                "`https` URL of a public repository without credentials",
                "release tag `vX.Y.Z` or `X.Y.Z`",
                "with or without `custom: true`",
                "`make roles-pull` without `inventory`",
                "python -m cli.contributing.update.custom_roles",
            ),
            PROJECT_ROOT / "cli" / "contributing" / "update" / "README.md": (
                "python -m cli.contributing.update.custom_roles",
                "peels to",
                "update-custom-roles",
            ),
        }
        for path, phrases in documents.items():
            text = read_text(str(path))
            for phrase in phrases:
                with self.subTest(document=path.name, phrase=phrase):
                    self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
