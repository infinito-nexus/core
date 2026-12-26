# covers: group_vars/all/08_networks.yml
"""The DNS address of a Kubernetes cluster follows the range of its Services."""

from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.subnet_host import FilterModule
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml

NETWORKS = load_yaml(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))


def _resolver(services: str) -> str:
    """
    Args:
        services: the range of the Services.

    Returns:
        The address the pods ask for names.
    """
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.filters.update(FilterModule().filters())
    template = env.from_string(NETWORKS["NETWORK_KUBERNETES_DNS_RESOLVER"])
    return template.render(NETWORK_KUBERNETES_SERVICE_CIDR=services)


class TestSubnetHostFilter(unittest.TestCase):
    def test_another_service_range_moves_the_cluster_dns(self) -> None:
        self.assertEqual("198.51.100.138", _resolver("198.51.100.128/25"))

    def test_a_range_nobody_set_yet_breaks_nothing(self) -> None:
        self.assertEqual("", _resolver(""))


if __name__ == "__main__":
    unittest.main()
