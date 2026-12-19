from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

DRILL = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "backup"
    / "base.sh"
)
CALL = re.compile(r'bash "\$\{TRIGGER_UNITS\}"')
FULL_CALL = re.compile(
    r"""bash "\$\{TRIGGER_UNITS\}"\s+'[^']+'\s+"\$\{UNIT_DUMPS\}\"""",
)


class TestTriggerUnitsContract(unittest.TestCase):
    def test_every_call_site_supplies_both(self) -> None:  # nocheck: test.text-presence -- call-site lint: every TRIGGER_UNITS call of the drill passes the dumps directory  # fmt: skip
        drill = read_text(str(DRILL))
        self.assertTrue(CALL.findall(drill))
        self.assertEqual(len(CALL.findall(drill)), len(FULL_CALL.findall(drill)))


if __name__ == "__main__":
    unittest.main()
