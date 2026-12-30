# covers: roles/web-app-polis/templates/keycloak/clients.json.j2 roles/web-app-polis/tests/unit/python/templates/_render.py roles/web-app-polis/templates/env/polis.j2 roles/web-app-polis/vars/main.yml roles/web-app-polis/meta/services.yml
from __future__ import annotations

import json
import unittest

from ._render import NO_MAIL, ONION_ORIGIN, ORIGIN, render, settings


class TestPolisClient(unittest.TestCase):
    def setUp(self) -> None:
        self.client = json.loads(render("keycloak/clients.json.j2", NO_MAIL, "guest"))

    def test_the_access_token_names_the_audience_the_server_checks(self) -> None:
        (mapper,) = self.client["protocolMappers"]
        self.assertEqual(
            mapper["config"]["included.client.audience"],
            settings("env/polis.j2", NO_MAIL, "guest")["AUTH_AUDIENCE"],
        )

    def test_the_token_carries_the_claim_the_server_reads_the_groups_from(
        self,
    ) -> None:
        self.assertIn(
            settings("env/polis.j2", NO_MAIL, "guest")["POLIS_GROUPS_CLAIM"],
            self.client["defaultClientScopes"],
        )

    def test_every_network_sibling_may_sign_in_and_out(self) -> None:
        origins = [ORIGIN, ONION_ORIGIN]
        redirects = [f"{origin}/*" for origin in origins]
        self.assertEqual(self.client["webOrigins"], origins)
        self.assertEqual(self.client["redirectUris"], redirects)
        self.assertEqual(
            self.client["attributes"]["post.logout.redirect.uris"].split("##"),
            redirects,
        )


if __name__ == "__main__":
    unittest.main()
