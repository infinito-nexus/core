import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_VARS = Path(PROJECT_ROOT) / "roles" / "web-svc-legal" / ROLE_FILE_VARS_MAIN


class TestLegalPageFiles(unittest.TestCase):
    def test_every_current_document_keeps_its_file(self) -> None:
        variables = DataLoader().load_from_file(str(_VARS), trusted_as_template=True)
        variables["LEGAL_DOCUMENTS"] = {
            name: {code: {"name": name, "lang": code} for code in ("en", "de")}
            for name in ("imprint", "ai")
        }
        files = Templar(loader=DataLoader(), variables=variables).template(
            variables["LEGAL_PAGE_FILES"]
        )
        self.assertEqual(
            ["ai.de.html", "ai.en.html", "imprint.de.html", "imprint.en.html"],
            sorted(files),
        )


if __name__ == "__main__":
    unittest.main()
