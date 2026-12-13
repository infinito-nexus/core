from __future__ import annotations

import re
import unittest

from cli.administration.deploy.development.common import DEV_INVENTORY_VARS_FILE
from utils.cache.files import PROJECT_ROOT, read_text

STATIC_ENV = PROJECT_ROOT / "default.env"


def _parse_env_default(file_text: str) -> str:
    pattern = re.compile(
        r'^\s*INFINITO_INVENTORY_VARS_FILE=(?P<value>"[^"]*"|\'[^\']*\'|[^\s#]+)\s*(#.*)?$',
        re.MULTILINE,
    )
    match = pattern.search(file_text)
    if not match:
        raise AssertionError(
            "Could not find INFINITO_INVENTORY_VARS_FILE assignment in "
            f"{STATIC_ENV}; pattern was tightened intentionally so any "
            "rewrite of that line forces a matching update here."
        )
    value = match.group("value")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1]
    return value


class TestInventoryVarsFileSpotDriftGuard(unittest.TestCase):
    def test_env_default_matches_python_fallback(self):  # nocheck: test.text-presence -- parses the default.env assignment and compares it with the imported Python constant  # fmt: skip
        env_default = _parse_env_default(read_text(str(STATIC_ENV)))
        self.assertEqual(
            env_default,
            DEV_INVENTORY_VARS_FILE,
            "INFINITO_INVENTORY_VARS_FILE default in default.env drifted from "
            "cli.administration.deploy.development.common.DEV_INVENTORY_VARS_FILE. "
            "Update both literals (or, better, rebase one on the other).",
        )


if __name__ == "__main__":
    unittest.main()
