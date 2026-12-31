# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import unittest

from utils.tls.aligned import RenderedPage

APP = "web-app-docs"
PROVIDER = "web-svc-cdn"
ONION = f"{'a' * 56}.onion"
CLEARNET_PAGE = "docs.example.org"
ONION_PAGE = f"docs.{ONION}"
CLEARNET_URL = "https://cdn.example.org"
ONION_URL = f"http://cdn.{ONION}"


def page(vhost, own, protocol, provider):
    """
    Args:
        vhost: the vhost being rendered, or None.
        own: the domains of the role, its primary one first.
        protocol: the scheme of the node.
        provider: the provider's own application entry.

    Returns:
        A page of the role beside a provider that serves clearnet first and
        onion second.
    """
    return RenderedPage(
        applications={APP: {}, PROVIDER: provider},
        domains={APP: own, PROVIDER: ["cdn.example.org", f"cdn.{ONION}"]},
        application_id=APP,
        protocol=protocol,
        vhost=vhost,
    )


class TestAPageNamesItsProviderInItsOwnNetwork(unittest.TestCase):
    def test_the_vhost_decides_host_and_scheme(self) -> None:
        own = [CLEARNET_PAGE, ONION_PAGE]
        for vhost, expected in ((CLEARNET_PAGE, CLEARNET_URL), (ONION_PAGE, ONION_URL)):
            with self.subTest(vhost=vhost):
                self.assertEqual(
                    page(vhost, own, "https", {}).url_of(PROVIDER), expected
                )

    def test_without_a_vhost_the_primary_domain_of_the_role_decides(self) -> None:
        for own, expected in (
            ([CLEARNET_PAGE, ONION_PAGE], CLEARNET_URL),
            ([ONION_PAGE, CLEARNET_PAGE], ONION_URL),
        ):
            with self.subTest(primary=own[0]):
                self.assertEqual(
                    page(None, own, "https", {}).url_of(PROVIDER), expected
                )

    def test_no_https_where_node_or_provider_has_none(self) -> None:
        own = [CLEARNET_PAGE]
        off = {"server": {"tls": {"enabled": False}}}
        for label, rendered in (
            ("node", page(CLEARNET_PAGE, own, "http", {})),
            ("provider", page(CLEARNET_PAGE, own, "https", off)),
        ):
            with self.subTest(without=label):
                self.assertEqual(rendered.url_of(PROVIDER), "http://cdn.example.org")


if __name__ == "__main__":
    unittest.main()
