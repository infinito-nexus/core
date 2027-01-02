# covers: plugins/lookup/legal_check.py utils/legal/** utils/roles/applications/services/sso.py roles/web-svc-legal/**

from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import Any

from ansible.plugins.loader import lookup_loader

from plugins.lookup.legal_check import SIGNED_IN_ROUTE, LookupModule
from tests.unit.python.utils.legal._fixtures import DOMAINS, applications
from utils.cache.files import PROJECT_ROOT
from utils.roles.applications.services.sso import gates_path, get_sso_config

APP = "web-app-gitea"
SELECTOR = "footer .right-links"


def _sso(enabled: bool = True, flavor: str = "oauth2", **oauth2: Any) -> dict[str, Any]:
    return {"enabled": enabled, "flavor": flavor, "oauth2": oauth2}


def _check(sso: dict[str, Any], **native: Any) -> dict[str, Any]:
    apps = applications()
    apps[APP]["services"]["sso"] = sso
    apps[APP]["legal"]["native_entry"].update(native)
    answers = {
        "applications": lambda terms: [apps],
        "domains": lambda terms: [DOMAINS],
        "network_url": lambda terms: [terms[0].replace(".example.org", ".onion")],
    }

    def get(name, *_args, **_kwargs):
        return mock.Mock(run=lambda terms, variables, **_options: answers[name](terms))

    variables = {"group_names": [APP], "playbook_dir": str(PROJECT_ROOT)}
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return LookupModule().run(
            [APP],
            variables=variables,
            legal={"imprint": "https://html.example.org/legal/imprint.html"},
            consent_cookie={},
        )[0]


class TestLegalCheckSignIn(unittest.TestCase):
    def test_a_gated_start_page_is_left_to_the_signed_in_check(self) -> None:
        spec = _check(_sso())
        self.assertEqual((spec["route"], spec["selector"]), (SIGNED_IN_ROUTE, SELECTOR))
        self.assertEqual([entry["topic"] for entry in spec["entries"]], ["imprint"])

    def test_a_page_a_guest_reaches_keeps_the_guest_check(self) -> None:
        for name, sso, native in (
            ("sign-in off", _sso(enabled=False), {}),
            ("the application signs in itself", _sso(flavor="oidc"), {}),
            ("open start page", _sso(acl={"blacklist": ["/user/login"]}), {}),
            (
                "open entry page",
                _sso(acl={"whitelist": ["/about"]}),
                {"page": "/about"},
            ),
        ):
            with self.subTest(name):
                self.assertEqual(_check(sso, **native)["route"], "selector")


class TestLegalCheckNetwork(unittest.TestCase):
    def test_an_entry_follows_the_vhost_unless_its_page_has_one_address(self) -> None:
        for native, host in (
            ({}, "html.onion"),
            ({"per_network": False}, "html.example.org"),
        ):
            with self.subTest(native=native):
                spec = _check(_sso(enabled=False), **native)
                self.assertEqual(
                    [entry["url"] for entry in spec["entries"]],
                    [f"https://{host}/legal/imprint.html"],
                )


class TestGatesPath(unittest.TestCase):
    def test_the_access_list_decides_per_path(self) -> None:
        restricted = [{"location": "/admin", "groups": ["g"]}]
        for oauth2, path, expected in (
            ({}, "/", True),
            ({"acl": {"whitelist": ["/api"]}}, "/", True),
            ({"acl": {"whitelist": ["/api"]}}, "/api/v1", False),
            ({"acl": {"blacklist": ["/login"]}}, "/", False),
            ({"acl": {"blacklist": ["/login"]}}, "/login", True),
            (
                {"acl": {"blacklist": ["/login"]}, "restricted_locations": restricted},
                "/admin",
                True,
            ),
        ):
            with self.subTest(oauth2=oauth2, path=path):
                sso = get_sso_config({APP: {"services": {"sso": _sso(**oauth2)}}}, APP)
                self.assertIs(gates_path(sso, path), expected)

    def test_the_longest_prefix_decides_between_whitelist_and_restricted(self) -> None:
        for whitelisted, restricted, path, expected in (
            ("/admin/public", "/admin", "/admin/public/logo", False),
            ("/admin/public", "/admin", "/admin/users", True),
            ("/shop", "/shop/admin", "/shop/admin/users", True),
            ("/shop", "/shop/admin", "/shop/cart", False),
            ("/shop", "/shop/admin", "/", True),
        ):
            with self.subTest(open=whitelisted, restricted=restricted, path=path):
                service = _sso(
                    acl={"whitelist": [whitelisted]},
                    restricted_locations=[{"location": restricted, "groups": ["g"]}],
                )
                sso = get_sso_config({APP: {"services": {"sso": service}}}, APP)
                self.assertIs(gates_path(sso, path), expected)


if __name__ == "__main__":
    unittest.main()
