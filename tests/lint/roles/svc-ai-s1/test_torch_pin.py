from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml

PIN = "AI_TORCH_VERSION"
GROUP_VARS = PROJECT_ROOT / "group_vars" / "all" / "16_ai.yml"


class TestTorchPin(unittest.TestCase):
    def test_the_pin_is_declared_once(self) -> None:
        group_vars = f"{PROJECT_ROOT / 'group_vars'}{os.sep}"
        others = [
            Path(path).relative_to(PROJECT_ROOT).as_posix()
            for path in iter_project_files(extensions=(".yml",))
            if path.startswith(group_vars)
            and path != str(GROUP_VARS)
            and re.search(rf"^{PIN}:", read_text(path), re.MULTILINE)
        ]
        self.assertEqual(others, [])
        self.assertIn(PIN, load_yaml(str(GROUP_VARS)))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
