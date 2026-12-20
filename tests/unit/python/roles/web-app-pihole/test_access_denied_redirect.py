# covers: roles/web-app-pihole/** tests/unit/*/roles/web-app-pihole/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import unittest.mock

from ansible.plugins.lookup import LookupBase

import plugins.lookup.network_handover as network_handover
from utils.cache.applications import get_application_defaults
from utils.cache.files import PROJECT_ROOT
from utils.domains.default_primary import default_domain_primary
from utils.roles.applications.config import get

ROLE = PROJECT_ROOT / "roles" / "web-app-pihole"
SCRIPT = ROLE / "templates" / "javascript.js.j2"
CLEARNET_DOMAIN = f"pihole.{default_domain_primary()}"
ONION_DOMAIN = "pihole." + "a" * 56 + ".onion"


class _Answer(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def _vhost_hands_over(domain: str) -> bool:
    applications = get_application_defaults()

    def _config(app, path, default):
        return get(applications, app, path, strict=False, default=default)

    answers = {"config": _config, "domain": lambda _app: CLEARNET_DOMAIN}
    loader = unittest.mock.MagicMock()
    loader.get.side_effect = lambda name, **_kwargs: _Answer(answers[name])
    lookup = network_handover.LookupModule()
    with unittest.mock.patch.object(network_handover, "lookup_loader", loader):
        return lookup.run([ROLE.name, domain], variables={"domain": domain})[0]


class TestOnionHandover(unittest.TestCase):
    def test_the_onion_vhost_hands_over_to_the_one_ftl_webserver_domain(self) -> None:
        self.assertIs(_vhost_hands_over(ONION_DOMAIN), True)

    def test_the_clearnet_vhost_keeps_serving(self) -> None:
        self.assertIs(_vhost_hands_over(CLEARNET_DOMAIN), False)


if __name__ == "__main__":
    unittest.main()
