import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_VARS = f"{PROJECT_ROOT}/roles/web-svc-coturn/{ROLE_FILE_VARS_MAIN}"


class TestDeniedPeerRefusal(unittest.TestCase):
    pattern: re.Pattern

    @classmethod
    def setUpClass(cls):
        cls.pattern = re.compile(load_yaml_any(_VARS)["COTURN_DENIED_PEER_REFUSAL"])

    def test_refusals_match(self):
        for line in (
            "2026-12-06T10:39:23.298+0000 INFO channel bind: error 403 ()",
            "create permission error 403 (Forbidden IP)",
            "channel bind: error 443 ()",
            "2026-12-06T15:49:35.973+0000 INFO error 440 ()",
        ):
            with self.subTest(line=line):
                self.assertIsNotNone(self.pattern.search(line))

    def test_other_outcomes_do_not_match(self):
        for line in (
            "INFO channel bind: success",
            "INFO allocate: error 401 (Unauthorized)",
            "channel bind: error 437 ()",
            "INFO error 401 ()",
            "",
        ):
            with self.subTest(line=line):
                self.assertIsNone(self.pattern.search(line))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
