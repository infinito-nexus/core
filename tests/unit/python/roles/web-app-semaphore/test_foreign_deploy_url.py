from __future__ import annotations

import unittest
import unittest.mock
from urllib.parse import urlsplit

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))

VARS = PROJECT_ROOT / "roles" / "web-app-semaphore" / ROLE_FILE_VARS_MAIN
PRIMARY = "main.example.test"
NODE = "b" * 56 + ".onion"


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def resolve(suffix: str, node: str) -> dict:
    """Resolve the shared-target fixture names on one stack.

    Args:
        suffix: the suffix ``lookup('domain', ...)`` answers every app under on
            the stack, ``PRIMARY`` on clearnet or ``NODE`` on Tor.
        node: the stack's node onion address, empty without Tor.

    Returns:
        ``{"url_host": ..., "keycloak_label": ...}`` the fixture hands the target.
    """
    stubs = {
        "domain": lambda app: (
            {"web-svc-html": "html", "web-app-keycloak": "auth"}[app] + "." + suffix
        ),
        "config": lambda _app, path, *_default: {"services.tor.node": node}[path],
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name in stubs:
            return _Stub(stubs[name])
        return real_get(name, *args, **kwargs)

    declared = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
    templar = Templar(
        loader=DataLoader(), variables={**declared, "DOMAIN_PRIMARY": PRIMARY}
    )
    with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
        return {
            "url_host": urlsplit(
                templar.template(declared["SEMAPHORE_DEPLOY_FIXTURE_URL"])
            ).hostname,
            "keycloak_label": templar.template(
                declared["SEMAPHORE_DEPLOY_FIXTURE_KEYCLOAK"]["host_label"]
            ),
        }


class TestTheTargetGetsItsClearnetNames(unittest.TestCase):
    def test_a_tor_stack_probes_the_targets_clearnet_vhost(self) -> None:
        self.assertEqual(resolve(NODE, NODE)["url_host"], "html.main.example.test")

    def test_a_tor_stack_hands_keycloak_its_clearnet_label(self) -> None:
        self.assertEqual(resolve(NODE, NODE)["keycloak_label"], "auth")

    def test_a_clearnet_name_on_a_tor_serving_stack_stays_clearnet(self) -> None:
        self.assertEqual(
            resolve(PRIMARY, NODE),
            {"url_host": "html.main.example.test", "keycloak_label": "auth"},
        )

    def test_a_clearnet_stack_keeps_its_names(self) -> None:
        self.assertEqual(
            resolve(PRIMARY, ""),
            {"url_host": "html.main.example.test", "keycloak_label": "auth"},
        )


if __name__ == "__main__":
    unittest.main()
