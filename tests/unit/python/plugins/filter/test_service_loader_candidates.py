# covers: plugins/filter/service/loader_candidates.py
import unittest

from plugins.filter.service.loader_candidates import FilterModule

ORDERED = [
    {"id": "email", "role": "web-app-mailu"},
    {"id": "sso", "role": "web-app-keycloak"},
    {"id": "ldap", "role": "svc-db-openldap"},
    {"id": "prometheus", "role": "web-app-prometheus"},
]


class TestServiceLoaderCandidates(unittest.TestCase):
    def setUp(self):
        self.candidates = FilterModule().filters()["service_loader_candidates"]

    def _ids(self, *per_host):
        required, groups, closures = zip(*per_host, strict=True)
        return [
            entry["id"]
            for entry in self.candidates(ORDERED, required, groups, closures)
        ]

    def test_drops_services_no_host_preloads(self):
        self.assertEqual(
            self._ids((["sso"], ["web-app-prometheus"], [])),
            ["sso", "prometheus"],
        )

    def test_closure_scopes_the_preload(self):
        self.assertEqual(
            self._ids((["email", "sso"], [], ["web-app-keycloak"])),
            ["sso"],
        )

    def test_union_over_hosts_keeps_the_registry_order(self):
        self.assertEqual(
            self._ids(
                (["prometheus"], [], []),
                ([], ["web-app-mailu"], []),
                (["ldap"], [], []),
            ),
            ["email", "ldap", "prometheus"],
        )

    def test_each_host_must_meet_both_conditions_itself(self):
        self.assertEqual(
            self._ids(
                (["ldap"], [], ["web-app-mailu"]),
                ([], [], ["svc-db-openldap"]),
            ),
            [],
        )

    def test_no_host_needs_nothing(self):
        self.assertEqual(self._ids(([], [], [])), [])


if __name__ == "__main__":
    unittest.main()
