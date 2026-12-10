import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.preflight import (
    FilterModule,
    preflight_address_plan,
    preflight_disk_usage,
    preflight_ip_families,
    preflight_migration_stacks,
    preflight_plan_agreement,
    preflight_port_cgroups,
    preflight_port_conflicts,
)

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
                "preflight_ip_families",
                "preflight_migration_stacks",
                "preflight_plan_agreement",
                "preflight_port_cgroups",
                "preflight_port_conflicts",
            },
        )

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
                ["2a01:4f8::1"],
                "default via fe80::1 dev eth0 proto ra metric 100 pref medium\n",
                "fd3c:9a51:7e02::/48",
                True,
                False,
            ),
            ["standard is refused in Swarm mode until the Swarm edge serves IPv6"],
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


if __name__ == "__main__":
    unittest.main()
