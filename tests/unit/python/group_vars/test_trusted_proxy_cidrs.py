# covers: group_vars/all/08_networks.yml
import ipaddress
import unittest
from pathlib import Path
from typing import ClassVar

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_NETWORK_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"
_AGGREGATES = (
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)
_FLAVORS = {"legacy": ["ipv4"], "standard": ["ipv6", "ipv4"]}


class TestTrustedProxyCidrs(unittest.TestCase):
    network_vars: ClassVar[dict]

    @classmethod
    def setUpClass(cls):
        cls.network_vars = load_yaml(_NETWORK_VARS)

    def _render(
        self, families: list[str]
    ) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        source = self.network_vars["NETWORK_TRUSTED_PROXY_CIDRS"]
        rendered = (
            NativeEnvironment(undefined=StrictUndefined)
            .from_string(source)
            .render(
                NETWORK_IP_FAMILIES=families,
                NETWORK_LOOPBACK_IPV4=self.network_vars["NETWORK_LOOPBACK_IPV4"],
                NETWORK_LOOPBACK_IPV6=self.network_vars["NETWORK_LOOPBACK_IPV6"],
                NETWORK_PRIVATE_CIDRS=self.network_vars["NETWORK_PRIVATE_CIDRS"],
            )
        )
        return [ipaddress.ip_network(entry, strict=False) for entry in rendered]

    def test_no_entry_trusts_the_ula_or_link_local_range(self):
        for flavor, families in _FLAVORS.items():
            for network in self._render(families):
                for aggregate in _AGGREGATES:
                    with self.subTest(flavor=flavor, entry=str(network)):
                        self.assertFalse(
                            network.version == 6 and network.supernet_of(aggregate),
                            f"{network} trusts every address of {aggregate}",
                        )

    def test_no_ipv6_entry_is_wider_than_one_network(self):
        for flavor, families in _FLAVORS.items():
            for network in self._render(families):
                if network.version == 6:
                    with self.subTest(flavor=flavor, entry=str(network)):
                        self.assertGreaterEqual(network.prefixlen, 64)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
