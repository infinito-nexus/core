# covers: group_vars/all/08_networks.yml
"""The DNS address of a Kubernetes cluster follows the range of its Services."""

from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.subnet_host import FilterModule
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml

NETWORKS = load_yaml(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))


class TestSubnetHostFilter(unittest.TestCase):
    def test_another_service_range_moves_the_cluster_dns(self) -> None:
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.filters.update(FilterModule().filters())
        resolver = env.from_string(NETWORKS["NETWORK_KUBERNETES_DNS_RESOLVER"])
        self.assertEqual(
            "198.51.100.138",
            resolver.render(NETWORK_KUBERNETES_SERVICE_CIDR="198.51.100.128/25"),
        )


if __name__ == "__main__":
    unittest.main()
