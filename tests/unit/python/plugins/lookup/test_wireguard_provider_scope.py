from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup import wireguard_provider_scope
from plugins.lookup.wireguard_provider_scope import LookupModule
from utils.networks.wireguard_provider import bridge_name

GROUPS = ["svc-net-wireguard", "web-app-agent", "web-app-other"]
EMPTY = {"dns": [], "bridge": ""}


def _applications(**provider) -> dict:
    profile = {
        "enabled": True,
        "dns": ["10.128.0.1", "10.128.0.2"],
        "scope": {"roles": ["web-app-agent"], "bridges": []},
    }
    profile.update(provider)
    return {"svc-net-wireguard": {"networks": {"provider": profile}}}


def _run(role: str, applications, groups=GROUPS) -> dict:
    def lookup(terms, variables):
        if not terms:
            raise AssertionError("the merged mapping of every application was built")
        if not isinstance(applications, dict):
            return [applications]
        return [applications.get(terms[0], terms[1])]

    loader = mock.MagicMock()
    loader.get.return_value.run.side_effect = lookup
    with mock.patch.object(wireguard_provider_scope, "lookup_loader", loader):
        return LookupModule().run([role], variables={"group_names": groups})[0]


class TestWireguardProviderScope(unittest.TestCase):
    def test_a_scoped_role_gets_resolvers_and_bridge_name(self):
        self.assertEqual(
            {
                "dns": ["10.128.0.1", "10.128.0.2"],
                "bridge": bridge_name("web-app-agent"),
            },
            _run("web-app-agent", _applications()),
        )

    def test_a_role_nothing_scopes_gets_nothing(self):
        cases = {
            "unscoped role": ("web-app-other", _applications(), GROUPS),
            "unscoped role beside malformed resolvers": (
                "web-app-other",
                _applications(dns="10.128.0.1"),
                GROUPS,
            ),
            "off the wireguard group": (
                "web-app-agent",
                _applications(),
                ["web-app-agent"],
            ),
            "off the group with a malformed block": (
                "web-app-agent",
                None,
                ["web-app-agent"],
            ),
            "provider disabled": (
                "web-app-agent",
                _applications(enabled=False),
                GROUPS,
            ),
            "provider disabled with a malformed scope": (
                "web-app-agent",
                _applications(enabled=False, scope="web-app-agent"),
                GROUPS,
            ),
        }
        for label, (role, applications, groups) in cases.items():
            with self.subTest(label):
                self.assertEqual(EMPTY, _run(role, applications, groups))

    def test_a_block_that_hides_whether_a_role_is_scoped_fails_loud(self):
        cases = {
            "enabled as a string": _applications(enabled="true"),
            "no provider block": {"svc-net-wireguard": {"networks": {}}},
            "scope not a mapping": _applications(scope=["web-app-agent"]),
            "roles not a list": _applications(scope={"roles": "web-app-agent"}),
            "dns not a list": _applications(dns="10.128.0.1"),
            "dns empty": _applications(dns=[]),
            "dns not an address": _applications(dns=["resolver"]),
            "applications not a mapping": None,
        }
        for label, applications in cases.items():
            with self.subTest(label), self.assertRaises(AnsibleError):
                _run("web-app-agent", applications)

    def test_off_the_group_the_applications_are_never_read(self):
        loader = mock.MagicMock()
        with mock.patch.object(wireguard_provider_scope, "lookup_loader", loader):
            LookupModule().run(
                ["web-app-agent"], variables={"group_names": ["web-app-agent"]}
            )
        loader.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
