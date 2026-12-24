# covers: ansible.cfg meta/categories.yml plugins/lookup/roles_with_service.py roles/** utils/cache/__init__.py utils/cache/yaml.py utils/domains/__init__.py utils/domains/primary_domain.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/dashboard.py utils/roles/applications/mcp.py utils/roles/categories.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
import unittest

from ansible.errors import AnsibleError

from ._harness import ONION, RolesWithServiceHarness


class RolesWithServiceCardTests(RolesWithServiceHarness, unittest.TestCase):
    def _card_target_role(self, service: str, **block_extra) -> dict:
        block = {"enabled": True, "shared": True}
        block.update(block_extra)
        return {
            "web-app-chat": {
                "services": {service: block},
                "domains": {
                    "canonical": {
                        "synapse": "matrix.example.com",
                        "element": "element.example.com",
                    }
                },
            },
        }

    def test_dashboard_card_key_targets_that_domain(self):
        applications = self._card_target_role("dashboard", card="element")
        entry = self._run(["dashboard"], applications)[0][0]
        self.assertEqual(
            (entry["canonical_domain"], entry["canonical_url"]),
            ("element.example.com", "https://element.example.com"),
        )

    def test_dashboard_card_follows_the_network_of_the_rendered_vhost(self):
        applications = self._card_target_role("dashboard", card="element")
        for vhost, expected in (
            (
                f"dashboard.{ONION}",
                (f"element.{ONION}", f"http://element.{ONION}"),
            ),
            (
                "dashboard.example.com",
                ("element.example.com", "https://element.example.com"),
            ),
        ):
            with self.subTest(vhost):
                entry = self._run(["dashboard"], applications, vars_={"domain": vhost})[
                    0
                ][0]
                self.assertEqual(
                    (entry["canonical_domain"], entry["canonical_url"]), expected
                )

    def test_dashboard_frames_only_a_card_that_stays_in_the_network_of_the_page(self):
        applications = self._card_target_role("dashboard")
        onion = {"web-app-chat": f"matrix.{ONION}"}
        for case, vhost, hosts, handover, framed in (
            ("same network", f"dashboard.{ONION}", onion, frozenset(), True),
            ("handover", f"dashboard.{ONION}", onion, {"web-app-chat"}, False),
            ("no onion sibling", f"dashboard.{ONION}", {}, frozenset(), False),
            ("clearnet", "dashboard.example.com", {}, {"web-app-chat"}, True),
        ):
            with self.subTest(case):
                entry = self._run(
                    ["dashboard"],
                    applications,
                    vars_={"domain": vhost},
                    url_hosts=hosts,
                    handover=handover,
                )[0][0]
                self.assertEqual(entry["iframe"], framed)

    def test_dashboard_card_domain_follows_the_onion_url(self):
        applications = self._card_target_role("dashboard", card="element")
        entry = self._run(
            ["dashboard"], applications, url_hosts={"web-app-chat": f"element.{ONION}"}
        )[0][0]
        self.assertEqual(
            (entry["canonical_domain"], entry["canonical_url"]),
            (f"element.{ONION}", f"https://element.{ONION}"),
        )

    def test_dashboard_without_card_key_targets_the_primary_domain(self):
        applications = self._card_target_role("dashboard")
        entry = self._run(["dashboard"], applications)[0][0]
        self.assertEqual(
            (entry["canonical_domain"], entry["canonical_url"]),
            ("matrix.example.com", "https://matrix.example.com"),
        )

    def test_dashboard_leaves_out_an_embeddable_role_without_a_card(self):
        applications = self._card_target_role("dashboard")
        applications["web-svc-pages"] = applications["web-app-chat"]
        ids = [entry["id"] for entry in self._run(["dashboard"], applications)[0]]
        self.assertEqual(ids, ["web-app-chat"])

    def test_dashboard_unknown_card_key_fails_loudly(self):
        applications = self._card_target_role("dashboard", card="nope")
        with self.assertRaisesRegex(AnsibleError, "nope"):
            self._run(["dashboard"], applications)

    def test_other_services_ignore_a_card_key(self):
        applications = self._card_target_role("prometheus", card="element")
        entry = self._run(["prometheus"], applications)[0][0]
        self.assertEqual(
            (entry["canonical_domain"], entry["canonical_url"]),
            ("matrix.example.com", "https://matrix.example.com"),
        )


if __name__ == "__main__":
    unittest.main()
