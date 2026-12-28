# covers: roles/web-svc-menu/** plugins/** utils/**
from __future__ import annotations

import json
import unittest
import unittest.mock as mock

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar, trust_as_template

from plugins.filter.dotenv import dotenv_unquote
from utils.cache.files import read_text
from utils.domains.default_primary import default_domain_primary

from . import PROJECT_ROOT

filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))

APP = "web-svc-menu"
SHOP = "web-app-shop"
SIGN_IN = "web-app-gate"
DASHBOARD = "web-app-dashboard"
TEMPLATE = PROJECT_ROOT / "roles" / APP / "templates" / "playwright.env.j2"
PRIMARY = default_domain_primary()
NODE = "a" * 56 + ".onion"
FOLDED = {SHOP: False, SIGN_IN: True}
DOMAINS = {
    app: [f"{name}.{PRIMARY}", f"{name}.{NODE}"]
    for app, name in (
        (APP, "menu"),
        (SHOP, "shop"),
        (SIGN_IN, "gate"),
        (DASHBOARD, "dashboard"),
    )
}


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def _config(application_id, key, *_fallback):
    menu = {"enabled": application_id in FOLDED, "folded": FOLDED.get(application_id)}
    answers = {
        "services.tor.node": NODE,
        "networks.reachability.handover": application_id == SIGN_IN,
        "services.menu": menu,
        "services.menu.enabled": menu["enabled"],
        "services.menu.folded": menu["folded"],
    }
    return answers[key]


def render(pass_domain: str) -> dict[str, list]:
    """Render the Playwright env of the bar for one pass.

    Args:
        pass_domain: the vhost of the pass, handed to the template as ``domain``.

    Returns:
        The decoded ``MENU_TARGET_ROLES_JSON`` and ``MENU_LANDING_ROLES_JSON``.
    """
    applications = {
        app: {
            "domains": {"canonical": [DOMAINS[app][0]]},
            "services": {"menu": {"enabled": True, "shared": True}, "dashboard": {}},
        }
        for app in FOLDED
    }
    stubs = {
        "domains": lambda *terms: DOMAINS[terms[0]] if terms else DOMAINS,
        "applications": lambda: applications,
        "config": _config,
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        return _Stub(stubs[name]) if name in stubs else real_get(name, *args, **kwargs)

    templar = Templar(
        loader=DataLoader(),
        variables={
            "application_id": APP,
            "domain": pass_domain,
            "DOMAIN_PRIMARY": PRIMARY,
            "TLS_ENABLED": True,
            "TLS_MODE": "letsencrypt",
            "group_names": ["svc-net-tor", *DOMAINS],
            "service_provider": {"legal": {"privacy": ""}},
        },
    )
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        rendered = templar.template(trust_as_template(read_text(str(TEMPLATE))))
    values = dict(row.split("=", 1) for row in rendered.splitlines() if "=" in row)
    return {
        key: json.loads(dotenv_unquote(values[key]))
        for key in ("MENU_TARGET_ROLES_JSON", "MENU_LANDING_ROLES_JSON")
    }


class TestLandings(unittest.TestCase):
    def test_an_onion_pass_names_the_sign_in_with_its_own_dashboard(self) -> None:
        env = render(DOMAINS[APP][1])
        self.assertEqual([t["id"] for t in env["MENU_TARGET_ROLES_JSON"]], [SHOP])
        (landing,) = env["MENU_LANDING_ROLES_JSON"]
        self.assertEqual(landing["id"], SIGN_IN)
        self.assertIn(DOMAINS[SIGN_IN][0], landing["url"])
        self.assertIn(DOMAINS[DASHBOARD][0], landing["dashboard"])
        self.assertTrue(landing["folded"])

    def test_a_clearnet_pass_opens_every_role_itself(self) -> None:
        env = render(DOMAINS[APP][0])
        self.assertCountEqual(
            [t["id"] for t in env["MENU_TARGET_ROLES_JSON"]], [SHOP, SIGN_IN]
        )
        self.assertEqual(env["MENU_LANDING_ROLES_JSON"], [])


if __name__ == "__main__":
    unittest.main()
