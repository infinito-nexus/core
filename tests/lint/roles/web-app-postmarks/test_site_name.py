from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-postmarks.test_site_name"
)
ROLE_DIR = _unit.ROLE_DIR
PATCHER = "javascript/patch_site_name.js"


class TestPostmarksSiteName(unittest.TestCase):
    def test_the_image_build_applies_the_staged_patch(self) -> None:
        staged = [
            item["dest"]
            for task in load_yaml_any(str(ROLE_DIR / "tasks" / "00_core.yml"))
            for item in task.get("loop") or []
            if isinstance(item, dict) and item.get("src") == PATCHER
        ]
        self.assertEqual(len(staged), 1, f"{PATCHER} must reach the build context once")

        dockerfile = read_text(str(ROLE_DIR / "files" / "Dockerfile"))
        copied = re.search(
            rf"^COPY {re.escape(staged[0])} (\S+)$", dockerfile, re.MULTILINE
        )
        self.assertIsNotNone(copied, "the build stage must copy the staged patch")
        self.assertRegex(
            dockerfile,
            rf"(?m)^RUN node {re.escape(copied.group(1))} /app/server\.js\b",
            "the build stage must run the patch on server.js",
        )


if __name__ == "__main__":
    unittest.main()
