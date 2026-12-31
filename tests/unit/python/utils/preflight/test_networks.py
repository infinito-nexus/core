# covers: utils/preflight/networks.py
import unittest

from utils.preflight.networks import (
    attached_strangers,
    ownership_errors,
    recreatable_networks,
    removable_stacks,
    service_strangers,
)

DECLARED = {
    "matomo": [("web-app-matomo", "192.168.31.0/24")],
    "postgres": [("svc-db-postgres", "192.168.200.0/24")],
}
SHARED = {
    "litellm": [
        ("web-app-litellm", "192.168.76.0/24"),
        ("svc-ai-litellm", "192.168.80.0/24"),
    ],
}


def _network(name, *subnets, project=None, scope=None):
    labels = {} if project is None else {"com.docker.compose.project": project}
    network = {
        "Name": name,
        "Labels": labels,
        "IPAM": {"Config": [{"Subnet": subnet} for subnet in subnets]},
    }
    if scope is not None:
        network["Scope"] = scope
    return network


class TestOwnershipErrors(unittest.TestCase):
    def test_networks_that_match_their_owner_pass(self):
        networks = [
            _network("matomo", "192.168.31.0/24", project="matomo"),
            _network("postgres", "192.168.200.0/24", project="postgres"),
        ]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_a_network_inside_its_widened_block_passes(self):
        networks = [_network("matomo", "192.168.31.0/28", project="matomo")]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_a_network_reaching_beyond_its_block_is_drift(self):
        networks = [_network("matomo", "192.168.30.0/23", project="matomo")]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                "network 'matomo' holds 192.168.30.0/23, but web-app-matomo declares 192.168.31.0/24"
            ],
        )

    def test_roles_sharing_an_entity_each_pass_with_their_subnet(self):
        networks = [_network("litellm", "192.168.80.0/24", project="litellm")]
        self.assertEqual(ownership_errors(networks, SHARED), [])

    def test_roles_sharing_an_entity_name_every_accepted_subnet_on_drift(self):
        networks = [_network("litellm", "192.168.90.0/24", project="litellm")]
        self.assertEqual(
            ownership_errors(networks, SHARED),
            [
                (
                    "network 'litellm' holds 192.168.90.0/24, but svc-ai-litellm "
                    "declares 192.168.80.0/24 or web-app-litellm declares 192.168.76.0/24"
                )
            ],
        )

    def test_system_and_auto_addressed_networks_pass(self):
        networks = [
            _network("bridge", "172.17.0.0/16"),
            {"Name": "host", "Labels": {}, "IPAM": {"Config": []}},
            {"Name": "none", "Labels": None, "IPAM": {"Config": None}},
            _network("matomo_default", "10.208.3.0/24", project="matomo"),
        ]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_an_ipv6_subnet_next_to_the_declared_one_passes(self):
        networks = [
            _network("matomo", "192.168.31.0/24", "fd00:31::/64", project="matomo")
        ]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_a_drifted_subnet_names_the_owner_and_both_subnets(self):
        networks = [_network("matomo", "192.168.40.0/24", project="matomo")]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                "network 'matomo' holds 192.168.40.0/24, but web-app-matomo declares 192.168.31.0/24"
            ],
        )

    def test_a_network_without_a_subnet_is_drift(self):
        networks = [
            {"Name": "matomo", "Labels": {"com.docker.compose.project": "matomo"}}
        ]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                "network 'matomo' holds no subnet, but web-app-matomo declares 192.168.31.0/24"
            ],
        )

    def test_a_foreign_compose_project_is_reported(self):
        networks = [_network("matomo", "192.168.31.0/24", project="nextcloud")]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                (
                    "network 'matomo' belongs to compose project 'nextcloud', "
                    "but it is the network of web-app-matomo"
                )
            ],
        )

    def test_an_unlabeled_network_on_its_subnet_passes(self):
        networks = [
            _network("matomo", "192.168.31.0/24"),
            _network("postgres", "192.168.200.0/24"),
        ]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_a_network_labelled_with_its_role_id_passes(self):
        networks = [_network("postgres", "192.168.200.0/24", project="svc-db-postgres")]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_an_unlabeled_network_off_its_subnet_is_still_drift(self):
        networks = [_network("matomo", "192.168.40.0/24")]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                "network 'matomo' holds 192.168.40.0/24, but web-app-matomo declares 192.168.31.0/24"
            ],
        )

    def test_a_foreign_network_on_a_declared_subnet_is_reported(self):
        networks = [_network("legacy", "192.168.200.0/25")]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                (
                    "network 'legacy' occupies 192.168.200.0/25, which svc-db-postgres "
                    "declares for its network 'postgres'"
                )
            ],
        )

    def test_a_secondary_network_of_the_owning_project_on_its_subnet_passes(self):
        declared = {"bigbluebutton": [("web-app-bigbluebutton", "10.7.7.0/24")]}
        networks = [
            _network("bigbluebutton_bbb-net", "10.7.7.0/24", project="bigbluebutton")
        ]
        self.assertEqual(ownership_errors(networks, declared), [])

    def test_a_foreign_project_on_a_declared_subnet_is_still_reported(self):
        networks = [_network("legacy_net", "192.168.200.0/25", project="legacy")]
        self.assertEqual(len(ownership_errors(networks, DECLARED)), 1)

    def test_an_owner_on_another_owners_subnet_reports_drift_and_clash(self):
        networks = [_network("matomo", "192.168.200.0/24", project="matomo")]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                "network 'matomo' holds 192.168.200.0/24, but web-app-matomo declares 192.168.31.0/24",
                (
                    "network 'matomo' occupies 192.168.200.0/24, which svc-db-postgres "
                    "declares for its network 'postgres'"
                ),
            ],
        )

    def test_an_ipv6_subnet_never_clashes_with_an_ipv4_declaration(self):
        networks = [_network("v6only", "::c0a8:1f00/120")]
        self.assertEqual(ownership_errors(networks, DECLARED), [])

    def test_a_drifted_swarm_network_names_the_stack_to_remove(self):
        networks = [
            _network("matomo", "192.168.40.0/24", project="matomo", scope="swarm")
        ]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                (
                    "network 'matomo' holds 192.168.40.0/24, but web-app-matomo "
                    "declares 192.168.31.0/24 (a swarm network: 'docker stack rm "
                    "matomo' removes it with its stack, then the deploy recreates both)"
                )
            ],
        )


UPGRADED = {
    "wazuh": [("web-app-wazuh", "192.168.82.0/24")],
    "ai-agent-broker": [("svc-ai-agent-broker", "192.168.81.0/24")],
}


class TestRecreatableNetworks(unittest.TestCase):
    def test_an_own_local_network_left_on_its_old_subnet_is_recreated(self):
        networks = [
            _network("wazuh", "192.168.81.0/24", project="wazuh", scope="local")
        ]
        self.assertEqual(
            recreatable_networks(networks, UPGRADED, {}),
            {"wazuh": ["wazuh", "web-app-wazuh"]},
        )

    def test_an_unlabelled_own_network_off_its_subnet_is_recreated(self):
        networks = [_network("wazuh", "192.168.81.0/24", scope="local")]
        self.assertEqual(list(recreatable_networks(networks, UPGRADED, {})), ["wazuh"])

    def test_a_network_on_its_declared_subnet_stays(self):
        networks = [
            _network("wazuh", "192.168.82.0/24", project="wazuh", scope="local")
        ]
        self.assertEqual(recreatable_networks(networks, UPGRADED, {}), {})

    def test_a_network_of_another_compose_project_stays(self):
        networks = [
            _network("wazuh", "192.168.81.0/24", project="legacy", scope="local")
        ]
        self.assertEqual(recreatable_networks(networks, UPGRADED, {}), {})

    def test_a_network_of_the_former_project_is_recreated_on_its_subnet(self):
        networks = [_network("wazuh", "192.168.82.0/24", project="siem", scope="local")]
        self.assertEqual(
            recreatable_networks(networks, UPGRADED, {"wazuh": ["siem"]}),
            {"wazuh": ["siem", "wazuh", "web-app-wazuh"]},
        )

    def test_a_former_project_opens_no_other_network(self):
        networks = [
            _network("wazuh", "192.168.82.0/24", project="legacy", scope="local"),
            _network(
                "ai-agent-broker", "192.168.81.0/24", project="siem", scope="local"
            ),
        ]
        self.assertEqual(
            recreatable_networks(networks, UPGRADED, {"wazuh": ["siem"]}), {}
        )
        self.assertEqual(len(ownership_errors(networks, UPGRADED)), 2)

    def test_a_swarm_network_of_the_former_project_stays(self):
        networks = [_network("wazuh", "192.168.82.0/24", project="siem", scope="swarm")]
        self.assertEqual(
            recreatable_networks(networks, UPGRADED, {"wazuh": ["siem"]}), {}
        )

    def test_a_swarm_network_stays(self):
        networks = [
            _network("wazuh", "192.168.81.0/24", project="wazuh", scope="swarm")
        ]
        self.assertEqual(recreatable_networks(networks, UPGRADED, {}), {})

    def test_a_network_no_role_names_stays(self):
        networks = [_network("legacy", "192.168.81.0/24", scope="local")]
        self.assertEqual(recreatable_networks(networks, UPGRADED, {}), {})

    def test_without_the_recreated_network_its_clash_is_gone_too(self):
        networks = [
            _network("wazuh", "192.168.81.0/24", project="wazuh", scope="local")
        ]
        self.assertEqual(len(ownership_errors(networks, UPGRADED)), 2)
        recreated = recreatable_networks(networks, UPGRADED, {})
        kept = [network for network in networks if network["Name"] not in recreated]
        self.assertEqual(ownership_errors(kept, UPGRADED), [])


class TestAttachedStrangers(unittest.TestCase):
    OWNERS = ("wazuh", "web-app-wazuh")

    def test_containers_of_the_owning_projects_pass(self):
        members = [("wazuh-manager", "wazuh", ""), ("wazuh-old", "web-app-wazuh", "")]
        self.assertEqual(attached_strangers("wazuh", self.OWNERS, members), [])

    def test_a_swarm_task_and_an_unlabelled_container_are_named(self):
        members = [("wazuh_manager.1", "", "wazuh"), ("adhoc", "", "")]
        self.assertEqual(
            attached_strangers("wazuh", self.OWNERS, members),
            [
                (
                    "network 'wazuh' has to be recreated, but container "
                    "'wazuh_manager.1' of stack 'wazuh' is attached to it, so the "
                    "pre-flight does not recreate the network"
                ),
                (
                    "network 'wazuh' has to be recreated, but container "
                    "'adhoc' of no compose project or stack is attached to it, so the "
                    "pre-flight does not recreate the network"
                ),
            ],
        )

    def test_on_a_swarm_network_only_the_tasks_of_its_stack_pass(self):
        members = [("wazuh_manager.1", "", "wazuh"), ("web_app.1", "", "web")]
        errors = attached_strangers("wazuh", (), members, stack="wazuh")
        self.assertEqual(len(errors), 1)
        self.assertIn("web_app.1", errors[0])


class TestRemovableStacks(unittest.TestCase):
    @staticmethod
    def _overlay(name, subnet, namespace, scope):
        network = _network(name, subnet, project=name, scope=scope)
        network["Id"] = f"{name}-id"
        if namespace:
            network["Labels"]["com.docker.stack.namespace"] = namespace
        return network

    def test_a_drifted_swarm_network_goes_with_its_own_stack(self):
        networks = [
            self._overlay("wazuh-relay", "10.9.0.0/24", "wazuh", "swarm"),
            self._overlay("wazuh", "192.168.81.0/24", "wazuh", "swarm"),
            self._overlay("web", "10.8.0.0/24", "web", "swarm"),
        ]
        self.assertEqual(
            removable_stacks(networks, UPGRADED),
            [
                {"stack": "wazuh", "name": "wazuh-relay", "id": "wazuh-relay-id"},
                {"stack": "wazuh", "name": "wazuh", "id": "wazuh-id"},
            ],
        )

    def test_every_other_network_stays(self):
        for name, network in (
            ("in place", self._overlay("wazuh", "192.168.82.0/24", "wazuh", "swarm")),
            ("no stack", self._overlay("wazuh", "192.168.81.0/24", "", "swarm")),
            ("other stack", self._overlay("wazuh", "192.168.81.0/24", "web", "swarm")),
            ("undeclared", self._overlay("web", "192.168.81.0/24", "web", "swarm")),
            (
                "local",
                self._overlay("wazuh", "192.168.81.0/24", "wazuh", "local"),
            ),
        ):
            with self.subTest(name):
                self.assertEqual(removable_stacks([network], UPGRADED), [])


class TestServiceStrangers(unittest.TestCase):
    def test_only_services_of_other_stacks_on_the_network_are_named(self):
        services = [
            ("wazuh_manager", "wazuh", ["wazuh-id"]),
            ("web_app", "web", ["web-id"]),
            ("by_id", "web", ["web-id", "wazuh-id"]),
            ("by_name", "", ["wazuh"]),
            ("proxy", "openresty", ["relay-id"]),
        ]
        removed = [
            {"stack": "wazuh", "name": "wazuh", "id": "wazuh-id"},
            {"stack": "wazuh", "name": "wazuh-relay", "id": "relay-id"},
        ]
        errors = service_strangers(removed, services)
        self.assertEqual(len(errors), 3)
        self.assertIn("network 'wazuh-relay'", errors[2])
        self.assertIn("service 'by_id' of stack 'web'", errors[0])
        self.assertIn("service 'by_name' of no compose project or stack", errors[1])


if __name__ == "__main__":
    unittest.main()
