import unittest

from ansible.errors import AnsibleFilterError

from . import load_plugin

PLUGIN = load_plugin("preflight")
FilterModule = PLUGIN.FilterModule
preflight_disk_usage = PLUGIN.preflight_disk_usage
preflight_port_cgroups = PLUGIN.preflight_port_cgroups
preflight_port_conflicts = PLUGIN.preflight_port_conflicts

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
                "preflight_disk_usage",
                "preflight_network_strangers",
                "preflight_port_cgroups",
                "preflight_port_conflicts",
                "preflight_service_strangers",
            },
        )

    def test_a_task_of_the_stack_that_goes_passes_and_another_one_fails(self):
        probe = {
            "item": {"stack": "wazuh", "name": "wazuh", "id": "wazuh-id"},
            "stdout": "wazuh_manager.1\t\twazuh\nweb_app.1\t\tweb\n",
        }
        errors = PLUGIN.preflight_network_strangers([probe])
        self.assertEqual(len(errors), 1)
        self.assertIn("web_app.1", errors[0])

    def test_a_service_of_another_stack_on_the_network_is_named(self):
        probe = {
            "stdout": "wazuh_manager\twazuh\twazuh-id \nweb_app\tweb\tweb-id wazuh-id \nplain\t\t"
        }
        stacks = [{"stack": "wazuh", "name": "wazuh", "id": "wazuh-id"}]
        errors = PLUGIN.preflight_service_strangers(probe, stacks)
        self.assertEqual(len(errors), 1)
        self.assertIn("web_app", errors[0])
        self.assertEqual(
            PLUGIN.preflight_service_strangers({"skipped": True}, stacks), []
        )
        with self.assertRaises(AnsibleFilterError):
            PLUGIN.preflight_service_strangers({"stdout": "garbage"}, stacks)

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

    def test_a_skipped_cgroup_probe_means_no_container(self):
        ss = 'tcp LISTEN 0 1 0.0.0.0:443 0.0.0.0:* users:(("docker-proxy",pid=7,fd=4))'
        self.assertEqual(preflight_port_conflicts(ss, {"skipped": True}, PORTS), [])


if __name__ == "__main__":
    unittest.main()
