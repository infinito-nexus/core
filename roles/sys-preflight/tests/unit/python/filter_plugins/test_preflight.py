import json
import unittest

from ansible.errors import AnsibleFilterError

from . import load_plugin

PLUGIN = load_plugin("preflight")
FilterModule = PLUGIN.FilterModule
preflight_address_plan = PLUGIN.preflight_address_plan
preflight_disk_usage = PLUGIN.preflight_disk_usage
preflight_hosts_union = PLUGIN.preflight_hosts_union
preflight_ip_families = PLUGIN.preflight_ip_families
preflight_kept_networks = PLUGIN.preflight_kept_networks
preflight_migration_stacks = PLUGIN.preflight_migration_stacks
preflight_plan_agreement = PLUGIN.preflight_plan_agreement
preflight_port_cgroups = PLUGIN.preflight_port_cgroups
preflight_port_conflicts = PLUGIN.preflight_port_conflicts
preflight_stack_containers = PLUGIN.preflight_stack_containers
preflight_swarm_borrowed = PLUGIN.preflight_swarm_borrowed
preflight_swarm_gateway_plan = PLUGIN.preflight_swarm_gateway_plan
preflight_swarm_migration_stacks = PLUGIN.preflight_swarm_migration_stacks
preflight_swarm_networks = PLUGIN.preflight_swarm_networks

SS_LINES = (
    'tcp LISTEN 0 100 0.0.0.0:25 0.0.0.0:* users:(("master",pid=812,fd=13))',
    'tcp LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("nginx",pid=3001,fd=6))',
    'tcp LISTEN 0 511 0.0.0.0:443 0.0.0.0:* users:(("docker-proxy",pid=7,fd=4))',
)
SS = "\n".join(SS_LINES)
PORTS = {
    "25": ["web-app-mailu (mailu.smtp)"],
    "80": ["svc-prx-openresty (openresty.http)"],
    "443": ["svc-prx-openresty (openresty.https)"],
}


class TestPreflightFilters(unittest.TestCase):
    def test_the_filters_are_registered(self):
        self.assertEqual(
            set(FilterModule().filters()),
            {
                "preflight_address_plan",
                "preflight_disk_usage",
                "preflight_hosts_union",
                "preflight_ip_families",
                "preflight_kept_networks",
                "preflight_migration_stacks",
                "preflight_network_strangers",
                "preflight_plan_agreement",
                "preflight_port_cgroups",
                "preflight_port_conflicts",
                "preflight_stack_containers",
                "preflight_swarm_borrowed",
                "preflight_swarm_gateway_plan",
                "preflight_swarm_migration_stacks",
                "preflight_swarm_networks",
            },
        )

    def test_own_containers_on_a_drifted_network_pass(self):
        probes = [
            {
                "item": {"name": "wazuh", "owners": ["wazuh", "web-app-wazuh"]},
                "stdout": "wazuh-manager\twazuh\t\nwazuh-indexer\tweb-app-wazuh\t\n",
            }
        ]
        self.assertEqual(PLUGIN.preflight_network_strangers(probes), [])

    def test_a_foreign_container_on_a_drifted_network_is_named(self):
        probes = [
            {
                "item": {"name": "wazuh", "owners": ["wazuh", "web-app-wazuh"]},
                "stdout": "wazuh-manager\twazuh\t\nprometheus\tprometheus\t\n",
            }
        ]
        self.assertEqual(
            PLUGIN.preflight_network_strangers(probes),
            [
                (
                    "network 'wazuh' has to be recreated, but container "
                    "'prometheus' of compose project 'prometheus' is attached to it, "
                    "so the pre-flight does not recreate the network"
                )
            ],
        )

    def test_no_drifted_network_lists_nothing(self):
        self.assertEqual(PLUGIN.preflight_network_strangers([]), [])

    def test_an_unparsable_member_probe_is_a_filter_error(self):
        probes = [{"item": {"name": "wazuh", "owners": ["wazuh"]}, "stdout": "x"}]
        with self.assertRaises(AnsibleFilterError):
            PLUGIN.preflight_network_strangers(probes)

    def test_disk_usage_reads_df_against_the_limit(self):
        output = "Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/sda1 10 9 1 95% /\n"
        self.assertEqual(
            preflight_disk_usage(output, ["/"], "90", "20"),
            [
                "/ lies on /, which is 95 % full with 0.0 GB free (limits 90 % and 20 GB)"
            ],
        )

    def test_unparsable_df_output_is_a_filter_error(self):
        with self.assertRaises(AnsibleFilterError):
            preflight_disk_usage("header only\n", ["/"], 90, 20)

    def test_the_cgroup_files_of_non_docker_listeners_are_listed(self):
        self.assertEqual(
            preflight_port_cgroups(SS, PORTS),
            ["/proc/812/cgroup", "/proc/3001/cgroup"],
        )

    def test_unparsable_ss_output_is_a_filter_error(self):
        with self.assertRaises(AnsibleFilterError):
            preflight_port_cgroups("garbage", PORTS)
        with self.assertRaises(AnsibleFilterError):
            preflight_port_conflicts("garbage", {"skipped": True}, PORTS)

    def test_a_containerised_listener_passes_and_a_host_one_fails(self):
        probe = {
            "stdout": "/proc/812/cgroup:0::/system.slice/postfix.service\n"
            "/proc/3001/cgroup:0::/system.slice/docker-0123456789abcdef.scope"
        }
        self.assertEqual(
            preflight_port_conflicts(SS, probe, PORTS),
            [
                (
                    "master (pid 812) listens on tcp 0.0.0.0:25, "
                    "which web-app-mailu (mailu.smtp) binds"
                )
            ],
        )

    def test_the_ip_family_check_takes_the_ansible_values(self):
        self.assertEqual(
            preflight_ip_families(["ipv4"], "::1", [], "", "", False, False),
            [],
        )
        self.assertEqual(
            preflight_ip_families(
                ["ipv6", "ipv4"],
                "2a01:4f8::1",
                [],
                "default via fe80::1 dev eth0 proto ra metric 100 pref medium\n",
                "fd3c:9a51:7e02::/48",
                True,
                False,
            ),
            ["ip6 2a01:4f8::1 is not an address of this host"],
        )
        self.assertEqual(
            preflight_ip_families(
                ["ipv6", "ipv4"],
                "2a01:4f8::1",
                [],
                "default via fe80::1 dev eth0 proto ra metric 100 pref medium\n",
                "fd3c:9a51:7e02::/48",
                False,
                False,
            ),
            [],
        )
        self.assertEqual(
            preflight_ip_families(
                ["ipv6", "ipv4"],
                "fd53:73a7:1db0::10",
                ["fd53:73a7:1db0::10"],
                "default via fd53:73a7:1db0::1 dev eth0 metric 1024 pref medium\n",
                "fd3c:9a51:7e02::/48",
                False,
                True,
            ),
            [],
        )

    def test_the_address_plan_check_takes_the_ansible_values(self):
        pools = [{"base": "10.208.0.0/12", "size": 24}]
        nested = [{"base": "192.168.68.0/22", "size": 24}]
        self.assertEqual(
            preflight_address_plan(
                "10.192.0.0/12",
                pools,
                "10.240.0.0/12",
                "10.100.0.0/16",
                nested,
                "192.168.67.1/24",
                "fd3c:9a51:7e02::/48",
            ),
            [],
        )
        self.assertEqual(
            preflight_address_plan(
                "10.192.0.0/12",
                pools,
                "10.210.0.0/16",
                "10.100.0.0/16",
                nested,
                "192.168.67.1/24",
                "",
            ),
            [
                (
                    "NETWORK_DOCKER_ADDRESS_POOLS (10.208.0.0/12) overlaps "
                    "NETWORK_TOR_VIRTUAL_CIDR (10.210.0.0/16)"
                )
            ],
        )

    def test_the_plan_agreement_reads_every_host_of_the_play(self):
        names = ["NETWORK_ROLE_INDEX_POOL", "NETWORK_ULA_PREFIX"]
        manager = {
            "NETWORK_ROLE_INDEX_POOL": "10.192.0.0/12",
            "NETWORK_ULA_PREFIX": "fd3c:9a51:7e02::/48",
            "unrelated": "manager",
        }
        hostvars = {
            "manager": manager,
            "worker": {**manager, "unrelated": "worker"},
        }
        self.assertEqual(
            preflight_plan_agreement(["manager", "worker"], hostvars, names), []
        )
        hostvars["worker"]["NETWORK_ULA_PREFIX"] = "fd11:2233:4455::/48"
        self.assertEqual(
            preflight_plan_agreement(["manager", "worker"], hostvars, names),
            [
                (
                    "NETWORK_ULA_PREFIX differs between the hosts of the swarm: "
                    "worker set 'fd11:2233:4455::/48'; manager set 'fd3c:9a51:7e02::/48'"
                )
            ],
        )

    def test_a_host_without_a_plan_variable_is_a_filter_error(self):
        with self.assertRaises(AnsibleFilterError):
            preflight_plan_agreement(
                ["manager"],
                {"manager": {"NETWORK_ULA_PREFIX": ""}},
                ["NETWORK_ROLE_INDEX_POOL", "NETWORK_ULA_PREFIX"],
            )

    def test_a_skipped_cgroup_probe_means_no_container(self):
        ss = 'tcp LISTEN 0 1 0.0.0.0:443 0.0.0.0:* users:(("docker-proxy",pid=7,fd=4))'
        self.assertEqual(preflight_port_conflicts(ss, {"skipped": True}, PORTS), [])

    def test_the_migration_reads_each_network_from_its_loop_var(self):
        results = [
            {
                "ansible_loop_var": "preflight_migrate_network",
                "preflight_migrate_network": "postgres",
                "stdout_lines": ["matomo\t/opt/compose/matomo", "probe\t"],
            }
        ]
        self.assertEqual(
            preflight_migration_stacks(results, "/opt/compose", ["postgres"]),
            {
                "stacks": ["/opt/compose/matomo"],
                "stranded": ["/opt/compose/matomo"],
                "strangers": ["container 'probe' on network 'postgres'"],
            },
        )
        self.assertEqual(
            preflight_kept_networks(results, "/opt/compose", ["matomo"], ["postgres"]),
            ["postgres"],
        )

    def test_the_stack_containers_read_the_container_listing(self):
        self.assertEqual(
            preflight_stack_containers(
                ["app\t/opt/compose/matomo", "db\t/opt/compose/matomo", "other\t"],
                ["/opt/compose/matomo"],
            ),
            ["db", "app"],
        )

    def test_an_empty_loop_plans_nothing(self):
        self.assertEqual(
            preflight_migration_stacks([], "/opt/compose", []),
            {"stacks": [], "stranded": [], "strangers": []},
        )

    def test_a_result_without_a_listing_is_a_filter_error(self):
        with self.assertRaises(AnsibleFilterError):
            preflight_migration_stacks(
                [{"ansible_loop_var": "preflight_migrate_network"}],
                "/opt/compose",
                [],
            )

    def test_the_swarm_networks_read_the_network_inspect(self):
        probe = {
            "stdout": json.dumps(
                [
                    {"Name": "matomo", "Scope": "swarm"},
                    {"Name": "litellm", "Scope": "local"},
                ]
            )
        }
        self.assertEqual(
            preflight_swarm_networks(probe, ["litellm", "matomo"], False),
            {
                "emptied": ["litellm", "matomo"],
                "local": ["litellm"],
                "swarm": ["matomo"],
            },
        )

    def test_an_unreadable_network_inspect_is_a_filter_error(self):
        with self.assertRaisesRegex(AnsibleFilterError, "^preflight_swarm_networks"):
            preflight_swarm_networks({"stdout": "not json"}, [], False)

    def test_the_swarm_plan_reads_one_service_per_loop_result(self):
        service = {
            "Spec": {
                "Name": "matomo_app",
                "Labels": {"com.docker.stack.namespace": "matomo"},
                "TaskTemplate": {"Networks": [{"Target": "id-matomo"}]},
            }
        }
        results = [{"stdout": json.dumps(service)}]
        networks = {"stdout": json.dumps([{"Name": "matomo", "Id": "id-matomo"}])}
        self.assertEqual(
            preflight_swarm_migration_stacks(
                results, networks, ["matomo"], False, ["matomo"]
            ),
            {
                "stacks": ["matomo"],
                "services": ["matomo_app"],
                "stranded": [],
                "strangers": [],
            },
        )
        swarm = {"stdout": json.dumps([{"Name": "matomo", "Scope": "swarm"}])}
        self.assertEqual(
            preflight_swarm_borrowed(results, swarm, ["matomo"], []), ["matomo"]
        )

    def test_a_swarm_without_services_plans_nothing(self):
        self.assertEqual(
            preflight_swarm_migration_stacks(
                [], {"stdout": "[]"}, ["matomo"], True, []
            ),
            {"stacks": [], "services": [], "stranded": [], "strangers": []},
        )

    def test_an_unreadable_service_inspect_is_a_filter_error(self):
        with self.assertRaisesRegex(AnsibleFilterError, "service inspect"):
            preflight_swarm_migration_stacks(
                [{"stdout": ""}], {"stdout": "[]"}, [], False, []
            )

    def test_the_gateway_plan_reads_each_node_probe(self):
        hostvars = {
            "manager": {"preflight_swarm_gateway": {"stdout": "false"}},
            "worker": {"preflight_swarm_gateway": {"stdout": "true\n"}},
        }
        self.assertEqual(
            preflight_swarm_gateway_plan(["manager", "worker"], hostvars, True),
            {"remove": ["manager"], "create": ["manager"]},
        )

    def test_a_node_outside_the_play_fails_the_gateway_plan(self):
        hostvars = {
            "manager": {"preflight_swarm_gateway": {"stdout": "true"}},
            "worker": {},
        }
        with self.assertRaisesRegex(AnsibleFilterError, "worker did not probe"):
            preflight_swarm_gateway_plan(["manager", "worker"], hostvars, True)

    def test_a_skipped_probe_fails_the_gateway_plan(self):
        hostvars = {"manager": {"preflight_swarm_gateway": {"skipped": True}}}
        with self.assertRaisesRegex(AnsibleFilterError, "manager did not probe"):
            preflight_swarm_gateway_plan(["manager"], hostvars, False)

    def test_the_gateway_plan_needs_a_boolean_flag(self):
        hostvars = {"manager": {"preflight_swarm_gateway": {"stdout": "true"}}}
        with self.assertRaisesRegex(AnsibleFilterError, "must be a boolean"):
            preflight_swarm_gateway_plan(["manager"], hostvars, "False")

    def test_the_hosts_union_merges_a_list_fact(self):
        hostvars = {
            "manager": {"preflight_migrate_entities": ["matomo", "postgres"]},
            "worker": {"preflight_migrate_entities": ["postgres", "gitea"]},
        }
        self.assertEqual(
            preflight_hosts_union(
                ["manager", "worker"], hostvars, "preflight_migrate_entities"
            ),
            ["gitea", "matomo", "postgres"],
        )

    def test_a_host_without_the_fact_fails_the_union(self):
        with self.assertRaisesRegex(AnsibleFilterError, "worker lacks"):
            preflight_hosts_union(
                ["worker"], {"worker": {}}, "preflight_migrate_entities"
            )


if __name__ == "__main__":
    unittest.main()
