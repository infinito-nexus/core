from __future__ import annotations

import unittest

from agents.routines.iterate import playwright
from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC

_STEPS = {step.id: step for step in playwright.STEPS}


class TestPlaywrightRoutine(unittest.TestCase):
    def test_edit_names_the_role_spec(self) -> None:
        self.assertIn(f"roles/<role>/{ROLE_FILE_PLAYWRIGHT_SPEC}", _STEPS["edit"].label)


if __name__ == "__main__":
    unittest.main()
