from __future__ import annotations

import importlib.util
import unittest

from utils import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT
    / "roles"
    / "svc-net-keepalived"
    / "filter_plugins"
    / "shared_address.py"
)
SHARED = "192.0.2.100"
SERVER = {
    "name": "server-1",
    "public": SHARED,
    "interfaces": ["lo", "eth0"],
    "addresses": ["192.0.2.1"],
}
OWN = {"host": "server-1", "interface": "eth0", "address": "192.0.2.1"}
PEER = {"host": "server-2", "interface": "eth0", "address": "192.0.2.2"}


def _problems(settings: dict, **server: object) -> list[str]:
    """
    Args:
        settings: what differs from usable settings of two servers.
        server: what differs from a server that fits them.
    """
    spec = importlib.util.spec_from_file_location("shared_address_plugin", PLUGIN)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    check = module.FilterModule().filters()["shared_address_problems"]
    usable = {
        "address": SHARED,
        "router_id": 51,
        "members": [OWN, PEER],
        "trusted_proxies": [],
    }
    return check({**usable, **settings}, {**SERVER, **server})


class TestSharedAddressProblems(unittest.TestCase):
    def test_usable_settings_have_no_problem(self) -> None:
        self.assertEqual(_problems({}), [])

    def test_settings_that_ship_empty_do_not_pass(self) -> None:
        shipped = {"address": "", "router_id": "", "members": []}

        self.assertTrue(_problems(shipped))

    def test_a_list_left_blank_is_named(self) -> None:
        for name in ("members", "trusted_proxies"):
            with self.subTest(name):
                (problem,) = _problems({name: None})
                self.assertIn(name, problem)

    def test_a_router_id_outside_one_byte_is_refused(self) -> None:
        for number, refused in ((0, True), (1, False), (255, False), (256, True)):
            with self.subTest(number):
                self.assertEqual(bool(_problems({"router_id": number})), refused)

    def test_a_server_that_is_no_member_is_refused(self) -> None:
        (problem,) = _problems({"members": [PEER]}, name="server-3")

        self.assertIn("server-3", problem)

    def test_a_member_has_the_interface_and_address_it_names(self) -> None:
        for facts in ({"interfaces": ["eth1"]}, {"addresses": ["192.0.2.3"]}):
            with self.subTest(facts):
                self.assertEqual(len(_problems({}, **facts)), 1)

    def test_only_several_members_need_the_address_in_dns(self) -> None:
        elsewhere = {"public": "192.0.2.1"}

        self.assertEqual(_problems({"members": [OWN]}, **elsewhere), [])
        self.assertEqual(len(_problems({}, **elsewhere)), 1)

    def test_a_proxy_is_trusted_only_as_a_narrow_foreign_network(self) -> None:
        trusted = ["198.51.100.7", "198.51.100.0/24", "10.0.0.0/8", "2001:db8::/32"]
        refused = [
            "0.0.0.0/0",
            "128.0.0.0/1",
            "127.0.0.1",
            "::1",
            "::ffff:127.0.0.1",
            "198.51.100.0/255.255.255.0",
            "198.51.100.0/33",
            "cdn.invalid",
        ]
        named = "\n".join(_problems({"trusted_proxies": [*trusted, *refused]}))

        self.assertEqual([proxy for proxy in trusted if f"'{proxy}'" in named], [])
        self.assertEqual([proxy for proxy in refused if f"'{proxy}'" not in named], [])


if __name__ == "__main__":
    unittest.main()
