# covers: roles/sys-preflight/tasks/families.yml
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.preflight.families import family_errors, flavor

STANDARD = ["ipv6", "ipv4"]
LEGACY = ["ipv4"]
GLOBAL_IP6 = "2a01:4f8:c17:1234::1"
ROUTE = "default via fe80::1 dev eth0 proto ra metric 100 expires 1798sec pref medium\n"
ULA = "fd3c:9a51:7e02::/48"
STACK_IP6 = "fd53:73a7:1db0::10"
STACK_ROUTE = "default via fd53:73a7:1db0::1 dev eth0 metric 1024 pref medium\n"


def _errors(**overrides):
    arguments = {
        "families": STANDARD,
        "ip6": GLOBAL_IP6,
        "host_ipv6_addresses": ["fe80::5054:ff:fe12:3456", GLOBAL_IP6],
        "ipv6_default_routes": ROUTE,
        "ula_prefix": ULA,
        "edge": True,
        "nested": False,
    }
    arguments.update(overrides)
    return family_errors(**arguments)


class TestFlavor(unittest.TestCase):
    def test_the_two_flavors_are_named(self):
        self.assertEqual(flavor(LEGACY), "legacy")
        self.assertEqual(flavor(STANDARD), "standard")

    def test_any_other_list_is_rejected(self):
        for families in (["ipv6"], ["ipv4", "ipv6"], [], ["ipv4", "ipv4"]):
            with self.subTest(families=families), self.assertRaises(ValueError):
                flavor(families)


class TestFamilyErrors(unittest.TestCase):
    def test_legacy_needs_nothing_from_the_host(self):
        self.assertEqual(
            _errors(
                families=LEGACY,
                ip6="::1",
                host_ipv6_addresses=[],
                ipv6_default_routes="",
                ula_prefix="",
                edge=False,
                nested=True,
            ),
            [],
        )

    def test_a_ready_standard_host_passes(self):
        self.assertEqual(_errors(), [])

    def test_the_address_is_compared_in_any_spelling(self):
        self.assertEqual(_errors(ip6="2a01:04f8:0c17:1234:0000:0000:0000:0001"), [])

    def test_an_unknown_list_is_reported(self):
        self.assertEqual(len(_errors(families=["ipv6"])), 1)

    def test_a_non_global_ip6_is_refused(self):
        for ip6 in (
            "",
            "::1",
            "fd3c:9a51:7e02::1",
            "2001:db8::1",
            "ff0e::1",
            "garbage",
        ):
            with self.subTest(ip6=ip6):
                self.assertEqual(
                    _errors(ip6=ip6, host_ipv6_addresses=[ip6]),
                    [f"standard needs a global ip6, got {ip6!r}"],
                )

    def test_a_global_ip6_the_host_does_not_hold_is_refused(self):
        self.assertEqual(
            _errors(host_ipv6_addresses=["fe80::5054:ff:fe12:3456"]),
            [f"ip6 {GLOBAL_IP6} is not an address of this host"],
        )

    def test_a_missing_default_route_is_refused(self):
        for routes in (
            "",
            "2a01:4f8::/32 via fe80::1 dev eth0 metric 1024 pref medium\n",
            "unreachable default dev lo metric 1024 pref medium\n",
            "unreachable default dev lo table 51820 metric 1024 pref medium\n",
        ):
            with self.subTest(routes=routes):
                self.assertEqual(
                    _errors(ipv6_default_routes=routes),
                    ["standard needs an IPv6 default route on this host"],
                )

    def test_a_multipath_default_route_counts(self):
        routes = (
            "default proto ra metric 1024 expires 1798sec pref medium\n"
            "\tnexthop via fe80::1 dev eth0 weight 1\n"
            "\tnexthop via fe80::2 dev eth1 weight 1\n"
        )
        self.assertEqual(_errors(ipv6_default_routes=routes), [])

    def test_a_default_only_in_a_policy_table_counts(self):
        routes = "default dev wg0 table 51820 metric 1024 pref medium\n"
        self.assertEqual(_errors(ipv6_default_routes=routes), [])

    def test_a_bad_ula_prefix_is_refused(self):
        for prefix in ("", "fd00::/48", "fd3c:9a51::/32"):
            with self.subTest(prefix=prefix):
                self.assertEqual(len(_errors(ula_prefix=prefix)), 1)

    def test_a_host_off_the_edge_need_not_hold_ip6(self):
        self.assertEqual(
            _errors(host_ipv6_addresses=["fe80::5054:ff:fe12:3456"], edge=False), []
        )

    def test_a_host_off_the_edge_still_needs_a_global_ip6(self):
        self.assertEqual(
            _errors(ip6="::1", host_ipv6_addresses=[], edge=False),
            ["standard needs a global ip6, got '::1'"],
        )

    def test_a_nested_host_may_hold_a_ula_ip6(self):
        self.assertEqual(
            _errors(
                ip6=STACK_IP6,
                host_ipv6_addresses=["fe80::42:acff:fe1e:a", STACK_IP6],
                ipv6_default_routes=STACK_ROUTE,
                nested=True,
            ),
            [],
        )

    def test_a_nested_host_still_passes_with_a_global_ip6(self):
        self.assertEqual(_errors(nested=True), [])

    def test_a_ula_ip6_outside_nested_docker_is_refused(self):
        self.assertEqual(
            _errors(ip6=STACK_IP6, host_ipv6_addresses=[STACK_IP6]),
            [f"standard needs a global ip6, got {STACK_IP6!r}"],
        )

    def test_a_nested_host_refuses_every_other_non_global_ip6(self):
        for ip6 in ("", "::1", "fc00::1", "fe80::1", "2001:db8::1", "garbage"):
            with self.subTest(ip6=ip6):
                self.assertEqual(
                    _errors(ip6=ip6, host_ipv6_addresses=[ip6], nested=True),
                    [
                        (
                            "standard needs a global or, in nested Docker, "
                            f"a ULA ip6, got {ip6!r}"
                        )
                    ],
                )

    def test_a_nested_ula_ip6_must_be_an_address_of_the_host(self):
        self.assertEqual(
            _errors(ip6=STACK_IP6, host_ipv6_addresses=[], nested=True),
            [f"ip6 {STACK_IP6} is not an address of this host"],
        )

    def test_a_nested_host_still_needs_a_default_route(self):
        self.assertEqual(
            _errors(
                ip6=STACK_IP6,
                host_ipv6_addresses=[STACK_IP6],
                ipv6_default_routes="",
                nested=True,
            ),
            ["standard needs an IPv6 default route on this host"],
        )

    def test_a_nested_ula_ip6_inside_the_deployment_prefix_is_refused(self):
        ip6 = "fd3c:9a51:7e02:2200::10"
        self.assertEqual(
            _errors(ip6=ip6, host_ipv6_addresses=[ip6], nested=True),
            [
                (
                    f"ip6 {ip6} lies inside NETWORK_ULA_PREFIX {ULA}, "
                    "which the role networks are carved from"
                )
            ],
        )

    def test_a_nested_swarm_worker_names_the_managers_ula(self):
        self.assertEqual(
            _errors(
                ip6="fd53:73a7:1db1::10",
                host_ipv6_addresses=["fe80::42:acff:fe1e:b", "fd53:73a7:1db1::11"],
                ipv6_default_routes="default via fd53:73a7:1db1::1 dev eth0 metric 1024 pref medium\n",
                nested=True,
                edge=False,
            ),
            [],
        )

    def test_every_defect_is_reported_at_once(self):
        self.assertEqual(
            len(_errors(ip6="::1", ipv6_default_routes="", ula_prefix="")),
            3,
        )


class TestFamilyPreflightTasks(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(
            PROJECT_ROOT / "roles/sys-preflight/tasks/families.yml"
        )

    def _index(self, module):
        return next(i for i, task in enumerate(self.tasks) if module in task)

    def test_the_addresses_are_reread_before_every_table_is_probed(self):
        setup = self._index("ansible.builtin.setup")
        probe = self._index("ansible.builtin.command")
        self.assertEqual(
            self.tasks[setup]["ansible.builtin.setup"]["gather_subset"],
            ["!all", "!min", "network"],
        )
        self.assertEqual(
            self.tasks[probe]["ansible.builtin.command"]["argv"],
            ["ip", "-6", "route", "show", "default", "table", "all"],
        )
        self.assertLess(setup, probe)

    def test_ip_is_installed_before_the_facts_and_the_probe_read_it(self):
        install = self._index("package_install")
        self.assertEqual(self.tasks[install]["package_install"]["id"], ["iproute"])
        self.assertLess(install, self._index("ansible.builtin.setup"))
        self.assertLess(install, self._index("ansible.builtin.command"))


if __name__ == "__main__":
    unittest.main()
