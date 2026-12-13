from __future__ import annotations

import os
import re
import unittest

from ansible.parsing.dataloader import DataLoader

from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files, read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-shopware"
RUNTIME_GATE = re.compile(r"RUNTIME in \[[^\]]*\]")


def _vars() -> dict:
    return DataLoader().load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )


class TestShowcaseSeed(unittest.TestCase):
    def test_the_runtime_list_is_the_one_the_playwright_stage_gates_on(self) -> None:
        stage = read_text(str(PROJECT_ROOT / "tasks/stages/02_server.yml"))
        playwright = stage[stage.index("test-e2e-playwright") :]
        self.assertEqual(
            RUNTIME_GATE.findall(_vars()["SHOPWARE_SHOWCASE_ENABLED"]),
            RUNTIME_GATE.findall(playwright)[:1],
        )

    def test_no_role_ships_spec_secrets(self) -> None:
        self.assertEqual(
            [
                path
                for path in iter_project_files()
                if path.endswith(
                    os.sep + "templates" + os.sep + "playwright.secrets.j2"
                )
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
