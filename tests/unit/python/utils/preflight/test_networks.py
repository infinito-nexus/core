# covers: utils/preflight/networks.py
import unittest

from utils.preflight.networks import ownership_errors, relocatable_networks

DECLARED = {
    "matomo": [("web-app-matomo", "192.168.31.0/24", "")],
    "postgres": [("svc-db-postgres", "192.168.200.0/24", "")],
}
SHARED = {
    "litellm": [
        ("web-app-litellm", "192.168.76.0/24", ""),
        ("svc-ai-litellm", "192.168.80.0/24", ""),
    ],
}
DUAL = {
    "matomo": [("web-app-matomo", "10.192.31.0/24", "fd3f:6fa1:8374:1f::/64")],
}


def _network(name, *subnets, project=None):
    labels = {} if project is None else {"com.docker.compose.project": project}
    return {
        "Name": name,
        "Labels": labels,
        "IPAM": {"Config": [{"Subnet": subnet} for subnet in subnets]},
    }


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

    def test_an_ipv6_subnet_its_role_does_not_declare_is_drift(self):
        networks = [
            _network("matomo", "192.168.31.0/24", "fd00:31::/64", project="matomo")
        ]
        self.assertEqual(
            ownership_errors(networks, DECLARED),
            [
                (
                    "network 'matomo' holds 192.168.31.0/24, fd00:31::/64, but "
                    "web-app-matomo declares 192.168.31.0/24"
                )
            ],
        )

    def test_a_dual_stack_network_on_both_declared_blocks_passes(self):
        networks = [
            _network(
                "matomo", "10.192.31.0/24", "fd3f:6fa1:8374:1f::/64", project="matomo"
            )
        ]
        self.assertEqual(ownership_errors(networks, DUAL), [])

    def test_a_network_missing_its_declared_ipv6_block_is_drift(self):
        networks = [_network("matomo", "10.192.31.0/24", project="matomo")]
        self.assertEqual(
            ownership_errors(networks, DUAL),
            [
                (
                    "network 'matomo' holds 10.192.31.0/24, but web-app-matomo "
                    "declares 10.192.31.0/24 and fd3f:6fa1:8374:1f::/64"
                )
            ],
        )

    def test_an_ipv6_subnet_outside_the_declared_block_is_drift(self):
        networks = [
            _network(
                "matomo", "10.192.31.0/24", "fd3f:6fa1:8374:20::/64", project="matomo"
            )
        ]
        self.assertEqual(len(ownership_errors(networks, DUAL)), 1)

    def test_an_ipv6_subnet_on_another_roles_block_clashes(self):
        networks = [_network("legacy", "10.200.0.0/24", "fd3f:6fa1:8374:1f::/80")]
        self.assertEqual(
            ownership_errors(networks, DUAL),
            [
                (
                    "network 'legacy' occupies fd3f:6fa1:8374:1f::/80, which "
                    "web-app-matomo declares for its network 'matomo'"
                )
            ],
        )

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
        declared = {"bigbluebutton": [("web-app-bigbluebutton", "10.7.7.0/24", "")]}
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


class TestRelocatableNetworks(unittest.TestCase):
    def test_drifted_networks_of_their_entity_are_relocatable_in_name_order(self):
        networks = [
            _network("postgres", "192.168.20.0/24", project="postgres"),
            _network("matomo", "192.168.40.0/24", project="matomo"),
        ]
        self.assertEqual(
            relocatable_networks(networks, DECLARED), ["matomo", "postgres"]
        )

    def test_networks_on_their_subnet_stay(self):
        networks = [
            _network("matomo", "192.168.31.0/28", project="matomo"),
            _network("postgres", "192.168.200.0/24", project="svc-db-postgres"),
        ]
        self.assertEqual(relocatable_networks(networks, DECLARED), [])

    def test_unlabeled_and_role_labelled_drift_is_relocatable(self):
        networks = [
            _network("matomo", "192.168.40.0/24"),
            _network("postgres", "192.168.20.0/24", project="svc-db-postgres"),
        ]
        self.assertEqual(
            relocatable_networks(networks, DECLARED), ["matomo", "postgres"]
        )

    def test_a_network_without_a_subnet_is_relocatable(self):
        networks = [
            {"Name": "matomo", "Labels": {"com.docker.compose.project": "matomo"}}
        ]
        self.assertEqual(relocatable_networks(networks, DECLARED), ["matomo"])

    def test_a_drifted_network_of_a_foreign_project_stays(self):
        networks = [_network("matomo", "192.168.40.0/24", project="nextcloud")]
        self.assertEqual(relocatable_networks(networks, DECLARED), [])

    def test_a_network_no_entity_owns_stays(self):
        networks = [
            _network("legacy", "192.168.200.0/25"),
            _network("matomo_default", "10.208.3.0/24", project="matomo"),
        ]
        self.assertEqual(relocatable_networks(networks, DECLARED), [])

    def test_a_shared_entity_stays_on_the_subnet_of_any_of_its_roles(self):
        networks = [_network("litellm", "192.168.76.0/24", project="litellm")]
        self.assertEqual(relocatable_networks(networks, SHARED), [])

    def test_a_switch_to_standard_relocates_the_ipv4_only_network(self):
        networks = [_network("matomo", "10.192.31.0/24", project="matomo")]
        self.assertEqual(relocatable_networks(networks, DUAL), ["matomo"])

    def test_a_switch_back_to_legacy_relocates_the_dual_stack_network(self):
        legacy = {"matomo": [("web-app-matomo", "10.192.31.0/24", "")]}
        networks = [
            _network(
                "matomo", "10.192.31.0/24", "fd3f:6fa1:8374:1f::/64", project="matomo"
            )
        ]
        self.assertEqual(relocatable_networks(networks, legacy), ["matomo"])

    def test_every_relocatable_network_is_reported_as_drift(self):
        networks = [
            _network("matomo", "192.168.40.0/24", project="matomo"),
            _network("postgres", "192.168.20.0/24", project="nextcloud"),
        ]
        errors = ownership_errors(networks, DECLARED)
        for name in relocatable_networks(networks, DECLARED):
            self.assertIn(f"network '{name}' holds", " ".join(errors))


if __name__ == "__main__":
    unittest.main()
