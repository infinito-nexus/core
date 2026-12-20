from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

SHIPPED_WEIGHTS = load_yaml(
    PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_SERVICES
)["litellm"]["router"]["weights"]


class TestShippedRouterWeights(unittest.TestCase):
    def test_the_shipped_weights_keep_locality_decisive(self) -> None:
        others = sum(v for k, v in SHIPPED_WEIGHTS.items() if k != "locality")
        self.assertGreater(
            SHIPPED_WEIGHTS["locality"],
            others,
            "every other factor together must not reach locality, or the "
            "shipped default stops being the safest one",
        )


if __name__ == "__main__":
    unittest.main()
