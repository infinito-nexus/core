# covers: roles/web-app-hermes/** roles/web-app-hermes/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.applications import get_lazy_applications
from utils.domains.default_primary import default_domain_primary
from utils.roles.applications.status_codes import accepted_status_codes
from utils.tests.caches import fresh_caches

APP = "web-app-hermes"
DOMAIN = f"hermes.ai.{default_domain_primary()}"


def accepted(networks: list[str]) -> list[int]:
    """Args:
        networks: the value the inventory sets at `server.allowed_networks`.

    Returns:
        The answers that prove the vhost is served, as the deploy probe reads them.
    """
    variables = {
        "group_names": [APP],
        "applications": {APP: {"server": {"allowed_networks": networks}}},
    }
    templar = Templar(loader=DataLoader(), variables=dict(variables))
    templar.available_variables = dict(variables)
    with fresh_caches(files_changed=False):
        applications = get_lazy_applications(variables=variables, templar=templar)
        return accepted_status_codes(applications, APP, DOMAIN)


class TestStatusCodes(unittest.TestCase):
    def test_a_refused_probe_counts_as_served_only_with_a_list(self) -> None:
        self.assertNotIn(403, accepted([]))
        self.assertIn(403, accepted(["10.100.0.0/24"]))


if __name__ == "__main__":
    unittest.main()
