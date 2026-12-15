from __future__ import annotations

import unittest

from cli.administration.deploy.development.env import INFRA_CONSUMER, POOL_CONSUMER
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml


class TestAPoolJobTakesTheCachesButNoInfraOfItsOwn(unittest.TestCase):
    def test_the_pool_override_keeps_the_cache_consumer_and_drops_the_network(
        self,
    ) -> None:
        pool = load_yaml(PROJECT_ROOT / POOL_CONSUMER)
        host = load_yaml(PROJECT_ROOT / INFRA_CONSUMER)
        self.assertEqual(
            pool["services"]["infinito"]["extends"],
            host["services"]["infinito"]["extends"],
        )
        self.assertEqual(
            ["networks" in pool, "networks" in pool["services"]["infinito"]],
            [False, False],
        )


if __name__ == "__main__":
    unittest.main()
