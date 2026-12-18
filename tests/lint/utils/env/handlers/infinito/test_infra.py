from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.env.handlers.infinito import infra as handler


class TestInfraHandler(unittest.TestCase):
    def test_default_env_carries_no_per_checkout_cache_address(self) -> None:
        text = read_text(str(PROJECT_ROOT / "default.env"))
        for key in handler.CACHE_IP_KEYS:
            self.assertNotIn(f"\n{key}=", text, key)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
