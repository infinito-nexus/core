# covers: utils/roles/required_by_coverage.py utils/modes.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.yaml import dump_yaml
from utils.modes import STACK_MODES
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.required_by_coverage import role_has_required_by

NAMED = {"roles": ["web-app-x"]}


class TestRoleHasRequiredBy(unittest.TestCase):
    def _has(self, required_by: Any) -> bool:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "svc-x" / ROLE_FILE_META_SERVICES
            target.parent.mkdir(parents=True)
            dump_yaml(target, {"x": {"required_by": required_by}})
            return role_has_required_by("svc-x", folder)

    def test_a_block_of_every_mode_counts(self) -> None:
        for mode in STACK_MODES:
            with self.subTest(mode):
                self.assertTrue(self._has({mode: NAMED}))
                self.assertFalse(self._has({mode: {"roles": []}}))

    def test_the_flat_form_counts(self) -> None:
        self.assertTrue(self._has(NAMED))
        self.assertFalse(self._has({}))


if __name__ == "__main__":
    unittest.main()
