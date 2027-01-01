# covers: ansible.cfg meta/distros.yml
import unittest

from cli.administration.inventory.provision.filters import (
    filter_dynamic_inventory,
    parse_roles_list,
)


class TestFilters(unittest.TestCase):
    def test_parse_roles_list_supports_commas_and_spaces(self):
        self.assertIsNone(parse_roles_list(None))
        self.assertIsNone(parse_roles_list([]))

        roles = parse_roles_list(
            [
                "web-app-nextcloud, web-app-matomo",
                "web-app-phpmyadmin",
                "web-app-nextcloud",
            ]
        )

        self.assertEqual(
            roles,
            {"web-app-nextcloud", "web-app-matomo", "web-app-phpmyadmin"},
        )

    def test_filter_dynamic_inventory_include(self):
        original_inventory = {
            "all": {
                "children": {
                    "web-app-nextcloud": {"hosts": {"localhost": {}}},
                    "web-app-matomo": {"hosts": {"localhost": {}}},
                    "web-app-phpmyadmin": {"hosts": {"localhost": {}}},
                }
            }
        }

        filtered = filter_dynamic_inventory(
            original_inventory,
            include_filter={"web-app-nextcloud", "web-app-phpmyadmin"},
            exclude_filter=None,
            legacy_roles_filter=None,
        )

        children = filtered["all"]["children"]
        self.assertIn("web-app-nextcloud", children)
        self.assertIn("web-app-phpmyadmin", children)
        self.assertNotIn("web-app-matomo", children)

    def test_filter_dynamic_inventory_exclude(self):
        original_inventory = {
            "all": {
                "children": {
                    "web-app-nextcloud": {"hosts": {"localhost": {}}},
                    "web-app-matomo": {"hosts": {"localhost": {}}},
                }
            }
        }

        filtered = filter_dynamic_inventory(
            original_inventory,
            include_filter=None,
            exclude_filter={"web-app-matomo"},
            legacy_roles_filter=None,
        )

        children = filtered["all"]["children"]
        self.assertIn("web-app-nextcloud", children)
        self.assertNotIn("web-app-matomo", children)

    def test_only_a_named_group_switches_the_inventory_to_kubernetes(self):
        groups = ("svc-k3s-member", "svc-k3s-server", "svc-k8s-api", "web-app-matomo")
        full = {"all": {"children": {name: {} for name in groups}}}

        def kept(include=None, exclude=None, legacy=None):
            return set(
                filter_dynamic_inventory(full, include, exclude, legacy)["all"][
                    "children"
                ]
            )

        self.assertEqual({"web-app-matomo"}, kept())
        self.assertEqual(set(), kept(exclude={"web-app-matomo"}))
        self.assertEqual({"svc-k8s-api"}, kept(include={"svc-k8s-api"}))
        self.assertEqual({"svc-k3s-member"}, kept(legacy={"svc-k3s-member"}))

    def test_a_role_of_kubernetes_alone_is_let_in_only_by_its_name(self):
        kubernetes_only = "svc-bkp-kubernetes-2-local"
        in_every_mode = "svc-ai-tika"
        children = {name: {} for name in (kubernetes_only, in_every_mode)}

        def kept(include=None, exclude=None, legacy=None):
            return set(
                filter_dynamic_inventory(
                    {"all": {"children": children}}, include, exclude, legacy
                )["all"]["children"]
            )

        self.assertEqual({in_every_mode}, kept())
        self.assertEqual({in_every_mode}, kept(exclude={"web-app-matomo"}))
        self.assertEqual({kubernetes_only}, kept(include={kubernetes_only}))
        self.assertEqual({kubernetes_only}, kept(legacy={kubernetes_only}))

    def test_filter_dynamic_inventory_legacy_roles(self):
        original_inventory = {"all": {"children": {"a": {}, "b": {}, "c": {}}}}

        filtered = filter_dynamic_inventory(
            original_inventory,
            include_filter=None,
            exclude_filter=None,
            legacy_roles_filter={"b", "c"},
        )

        self.assertEqual(set(filtered["all"]["children"].keys()), {"b", "c"})
