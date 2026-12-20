# covers: ansible.cfg meta/categories.yml plugins/lookup/roles_with_service.py roles/web-app-keycloak/vars/main.yml roles/web-app-moodle/vars/main.yml roles/web-app-nextcloud/vars/main.yml utils/cache/__init__.py utils/cache/yaml.py utils/domains/__init__.py utils/domains/primary_domain.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/dashboard.py utils/roles/applications/mcp.py utils/roles/categories.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
import unittest

from ansible.errors import AnsibleError

from ._harness import NETWORK_APPLICATIONS, ONION_URL_HOSTS, RolesWithServiceHarness


class RolesWithServiceNetworkTests(RolesWithServiceHarness, unittest.TestCase):
    def _network_ids(self, url_hosts: dict, **kwargs) -> list[str]:
        result = self._run(
            ["design"],
            NETWORK_APPLICATIONS,
            url_hosts=url_hosts,
            handover=frozenset({"web-app-moodle"}),
            **kwargs,
        )[0]
        return [r["id"] for r in result]

    def test_network_keeps_only_roles_whose_page_renders_there(self):
        self.assertEqual(
            self._network_ids(ONION_URL_HOSTS, network="tor"),
            ["web-app-nextcloud"],
            "the issuer keeps its clearnet URL and the handover sibling only "
            "redirects to clearnet, so neither renders its page on tor",
        )

    def test_the_canonical_network_keeps_the_issuer_and_the_handover_role(self):
        self.assertEqual(
            self._network_ids({}, network="clearnet"),
            ["web-app-keycloak", "web-app-moodle", "web-app-nextcloud"],
        )

    def test_without_network_kwarg_no_role_is_dropped(self):
        self.assertEqual(
            self._network_ids(ONION_URL_HOSTS),
            ["web-app-keycloak", "web-app-moodle", "web-app-nextcloud"],
        )

    def test_an_unknown_network_fails_loudly(self):
        with self.assertRaises(AnsibleError):
            self._network_ids({}, network="onion")


if __name__ == "__main__":
    unittest.main()
