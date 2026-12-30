from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

GATEWAY_ENTITY = "litellm"


class TestBackGatewayContract(unittest.TestCase):
    def test_every_role_that_runs_the_gateway_service_is_excluded(self) -> None:
        for path in sorted(PROJECT_ROOT.glob(f"roles/*/{ROLE_FILE_META_SERVICES}")):
            block = load_yaml_any(str(path)).get("litellm")
            if isinstance(block, dict) and "modes" in block:
                role = path.relative_to(PROJECT_ROOT / "roles").parts[0]
                with self.subTest(role=role):
                    self.assertEqual(entity_name(role), GATEWAY_ENTITY)


if __name__ == "__main__":
    unittest.main()
