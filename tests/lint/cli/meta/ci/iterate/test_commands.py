from __future__ import annotations

import re
import unittest

from cli.meta.ci.iterate import plan
from utils.cache.files import PROJECT_ROOT, read_text


class TestDefaultDisableMatchesTheComposeSkill(unittest.TestCase):
    def test_the_skill_documents_the_same_keys(self) -> None:
        skill = read_text(
            str(PROJECT_ROOT / "agents" / "skills" / "i8-iterate-compose" / "SKILL.md")
        )
        documented = re.search(r"Default `disable=([^`]+)`", skill)
        self.assertIsNotNone(documented)
        self.assertEqual(tuple(documented.group(1).split(",")), plan.DEFAULT_DISABLE)


if __name__ == "__main__":
    unittest.main()
