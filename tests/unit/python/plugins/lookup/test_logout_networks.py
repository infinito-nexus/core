# covers: ansible.cfg default.env
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

import plugins.lookup.logout_networks as logout_networks_mod
from utils.networks.reachability import CLEARNET, TOR

ONION = "a" * 56 + ".onion"
CONDUCTOR = "web-svc-logout"
DASHBOARD = "web-app-dashboard"
BOTH = {
    CONDUCTOR: ["logout.example.test", f"logout.{ONION}"],
    DASHBOARD: ["dashboard.example.test", f"dashboard.{ONION}"],
}
TEMPLATES = {"{{ company_oidc }}": {"URL": "https://idp.example"}}


def networks(
    served: tuple[str, ...],
    domains: dict[str, list[str]],
    override: dict[str, str] | str,
    *terms: str,
) -> list[str]:
    """
    Args:
        served: the networks the node serves.
        domains: per role the vhosts it is served under, canonical first.
        override: ``OIDC_OVERRIDE`` of the inventory, a key of ``TEMPLATES``
            when it is a template.
        terms: the terms of the lookup.
    """
    answers = {
        "domain": lambda role: domains[role][0],
        "network_served": lambda name: name in served,
        "network_siblings": lambda domain: next(
            names for names in domains.values() if domain in names
        ),
    }
    loader = mock.MagicMock()
    loader.get.side_effect = lambda name, **_: mock.MagicMock(
        run=lambda args, **_kwargs: [answers[name](*args)]
    )
    lookup = logout_networks_mod.LookupModule()
    lookup._loader = mock.MagicMock()
    lookup._templar = mock.MagicMock(
        template=lambda value: value if isinstance(value, dict) else TEMPLATES[value]
    )
    with mock.patch.object(logout_networks_mod, "lookup_loader", loader):
        return lookup.run(list(terms), variables={"OIDC_OVERRIDE": override})[0]


class TestLogoutNetworks(unittest.TestCase):
    def test_a_mixed_node_names_the_network_beside_the_conductor(self):
        self.assertEqual(networks((CLEARNET, TOR), BOTH, {}), [TOR])

    def test_a_node_on_one_network_names_none(self):
        for name, index in ((CLEARNET, 0), (TOR, 1)):
            with self.subTest(name):
                single = {role: [names[index]] for role, names in BOTH.items()}
                self.assertEqual(networks((name,), single, {}), [])

    def test_a_conductor_on_the_clearnet_only_still_leaves_the_onion(self):
        domains = {**BOTH, CONDUCTOR: BOTH[CONDUCTOR][:1]}
        self.assertEqual(networks((CLEARNET, TOR), domains, {}), [TOR])
        self.assertEqual(networks((CLEARNET, TOR), domains, {}, CONDUCTOR), [])

    def test_a_role_narrows_the_answer_to_its_own_networks(self):
        domains = {**BOTH, DASHBOARD: BOTH[DASHBOARD][:1]}
        self.assertEqual(networks((CLEARNET, TOR), domains, {}, CONDUCTOR), [TOR])
        self.assertEqual(networks((CLEARNET, TOR), domains, {}, DASHBOARD), [])

    def test_an_external_issuer_names_none(self):
        for override in (*TEMPLATES, *TEMPLATES.values()):
            with self.subTest(override=override):
                self.assertEqual(networks((CLEARNET, TOR), BOTH, override), [])

    def test_more_than_one_role_fails_loudly(self):
        with self.assertRaises(AnsibleError):
            networks((CLEARNET, TOR), BOTH, {}, CONDUCTOR, DASHBOARD)


if __name__ == "__main__":
    unittest.main()
