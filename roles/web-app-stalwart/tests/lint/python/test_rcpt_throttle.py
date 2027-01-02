from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

VARS = load_yaml_any(
    str(PROJECT_ROOT / "roles" / "web-app-stalwart" / ROLE_FILE_VARS_MAIN),
    default_if_missing={},
)


class TestRecipientThrottle(unittest.TestCase):
    def test_the_rule_is_the_complement_of_the_relay_rule(self):
        self.assertEqual(
            VARS["STALWART_RELAY_RULE"], "!" + VARS["STALWART_RCPT_THROTTLE_RULE"]
        )


if __name__ == "__main__":
    unittest.main()
