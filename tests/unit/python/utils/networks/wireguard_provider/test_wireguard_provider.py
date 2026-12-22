from __future__ import annotations

import unittest
import unittest.mock as mock

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks import wireguard_provider
from utils.networks.wireguard_provider import (
    bridge_name,
    plan,
    violations,
)
from utils.roles.mapping import ROLE_FILE_META_NETWORKS, ROLE_FILE_VARS_MAIN

ROLE = f"{PROJECT_ROOT}/roles/svc-net-wireguard"
KEY = "A" * 43 + "="
OTHER_KEY = "B" * 43 + "="
INTERNAL = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
MESH_POOL = "10.100.0.0/16"
LOCAL_V4 = [*INTERNAL, "169.254.0.0/16", "224.0.0.0/4", "255.255.255.255"]
ROLE_SUBNETS = {"web-app-agent": "192.168.101.0/24"}

MESHES = {
    "wg0": {
        "name": "wg0",
        "host": "pi",
        "address": "10.100.0.5",
        "peers": [{"host": "central", "address": "10.100.0.1", "public_key": KEY}],
    }
}


def _profile(**overrides) -> dict:
    profile = {
        "enabled": True,
        "address": "10.150.20.30/32",
        "public_key": KEY,
        "endpoint": {"host": "vpn.example.org", "port": 1637},
        "allowed_ips": ["0.0.0.0/0"],
        "dns": ["10.128.0.1"],
        "scope": {
            "roles": ["web-app-agent"],
            "bridges": [{"name": "agentbr0", "subnet": "192.168.243.0/24"}],
        },
        "forwards": [
            {
                "port": 51413,
                "protocol": "tcp",
                "target": "192.168.243.10",
                "target_port": 51413,
            }
        ],
        "lan_ports": [{"port": 8080, "protocol": "tcp"}],
        "lan_egress": [{"address": "192.168.1.20", "port": 8123, "protocol": "tcp"}],
        "mesh": [{"mesh": "wg0", "host": "central", "port": 4000, "protocol": "tcp"}],
    }
    profile.update(overrides)
    return profile


def _violations(profile, **overrides) -> list[str]:
    arguments = {
        "private_key": KEY,
        "preshared_key": "",
        "interface": "wg-provider",
        "meshes": MESHES,
        "role_subnets": ROLE_SUBNETS,
        "mesh_pool": MESH_POOL,
        "internal_cidrs": INTERNAL,
        "dns_port": 53,
    }
    arguments.update(overrides)
    arguments.setdefault(
        "role_refusals", {role: [] for role in arguments["role_subnets"]}
    )
    return violations(profile, **arguments)


def _plan(profile, meshes=None) -> dict:
    return plan(
        profile,
        meshes=MESHES if meshes is None else meshes,
        role_subnets=ROLE_SUBNETS,
        local_v4=LOCAL_V4,
    )


class TestViolations(unittest.TestCase):
    def assert_refused_at(self, found: list[str], path: str) -> None:
        self.assertTrue(
            any(finding.startswith(path + " ") for finding in found),
            f"no finding names {path}: {found}",
        )

    def test_a_complete_profile_passes(self):
        self.assertEqual([], _violations(_profile()))

    def test_unknown_keys_are_refused(self):
        cases = {
            "networks.provider.interface": _profile(interface="wg9"),
            "networks.provider.scope.host": _profile(
                scope={"roles": [], "bridges": [], "host": True}
            ),
            "networks.provider.endpoint.ipv6": _profile(
                endpoint={"host": "vpn.example.org", "port": 1, "ipv6": True}
            ),
            "networks.provider.forwards[0].note": _profile(
                forwards=[
                    {
                        "port": 1,
                        "protocol": "tcp",
                        "target": "192.168.243.10",
                        "target_port": 1,
                        "note": "x",
                    }
                ]
            ),
        }
        for path, profile in cases.items():
            with self.subTest(path=path):
                self.assert_refused_at(_violations(profile), path)

    def test_a_missing_key_is_refused(self):
        for key in ("dns", "lan_egress", "mesh"):
            profile = _profile()
            del profile[key]
            with self.subTest(key=key):
                self.assert_refused_at(_violations(profile), f"networks.provider.{key}")
        profile = _profile()
        del profile["endpoint"]["port"]
        self.assert_refused_at(_violations(profile), "networks.provider.endpoint.port")

    def test_ipv6_profile_entries_are_refused(self):
        cases = {
            "networks.provider.address": _profile(address="fd00::2/128"),
            "networks.provider.allowed_ips[1]": _profile(
                allowed_ips=["0.0.0.0/0", "::/0"]
            ),
            "networks.provider.dns[0]": _profile(dns=["fd00::53"]),
            "networks.provider.endpoint.host": _profile(
                endpoint={"host": "2001:db8::1", "port": 1637}
            ),
        }
        for path, profile in cases.items():
            with self.subTest(path=path):
                found = _violations(profile)
                self.assert_refused_at(found, path)
                self.assertTrue(any("IPv6" in finding for finding in found))

    def test_a_malformed_key_is_refused(self):
        for bad in ("short", "A" * 44, KEY[:-2] + "B="):
            with self.subTest(key=bad):
                self.assert_refused_at(
                    _violations(_profile(public_key=bad)),
                    "networks.provider.public_key",
                )
                self.assert_refused_at(
                    _violations(_profile(), preshared_key=bad),
                    "secrets.credentials.provider_preshared_key",
                )

    def test_enabled_without_private_key_is_refused(self):
        self.assert_refused_at(
            _violations(_profile(), private_key=""),
            "secrets.credentials.provider_private_key",
        )
        disabled = _profile(enabled=False)
        self.assertEqual([], _violations(disabled, private_key=""))

    def test_an_endpoint_port_out_of_range_is_refused(self):
        for port in (0, 65536, "1637", True):
            with self.subTest(port=port):
                self.assert_refused_at(
                    _violations(
                        _profile(endpoint={"host": "vpn.example.org", "port": port})
                    ),
                    "networks.provider.endpoint.port",
                )

    def test_a_misplaced_scope_subnet_is_refused(self):
        for subnet in ("192.168.243.1/24", "10.100.7.0/24", "198.51.100.0/24"):
            with self.subTest(subnet=subnet):
                profile = _profile(
                    scope={"roles": [], "bridges": [{"name": "br0", "subnet": subnet}]},
                    forwards=[],
                )
                self.assert_refused_at(
                    _violations(profile), "networks.provider.scope.bridges[0].subnet"
                )
        found = _violations(_profile(), role_subnets={"web-app-agent": "10.100.1.0/24"})
        self.assert_refused_at(found, "networks.provider.scope.roles[0]")

    def test_a_scoped_role_without_a_local_subnet_is_refused(self):
        found = _violations(_profile(), role_subnets={"web-app-agent": ""})
        self.assert_refused_at(found, "networks.provider.scope.roles[0]")
        self.assertEqual([], _violations(_profile()))

    def test_a_role_its_own_files_keep_out_is_refused(self):
        found = _violations(
            _profile(), role_refusals={"web-app-agent": ["runs network_mode: host"]}
        )
        self.assert_refused_at(found, "networks.provider.scope.roles[0]")
        unchecked = _violations(_profile(), role_refusals={"web-app-other": []})
        self.assert_refused_at(unchecked, "networks.provider.scope.roles[0]")
        self.assertEqual(
            [], _violations(_profile(), role_refusals={"web-app-agent": []})
        )

    def test_a_bridge_name_the_kernel_refuses_is_refused(self):
        for name in ("a" * 16, "br 0", ""):
            with self.subTest(name=name):
                profile = _profile(
                    scope={
                        "roles": [],
                        "bridges": [{"name": name, "subnet": "192.168.243.0/24"}],
                    }
                )
                self.assert_refused_at(
                    _violations(profile), "networks.provider.scope.bridges[0].name"
                )

    def test_a_scope_without_dns_is_refused(self):
        self.assert_refused_at(_violations(_profile(dns=[])), "networks.provider.dns")

    def test_dns_outside_allowed_ips_is_refused(self):
        found = _violations(_profile(allowed_ips=["10.64.0.0/16"]))
        self.assert_refused_at(found, "networks.provider.dns[0]")

    def test_a_forward_outside_the_scope_is_refused(self):
        outside = _profile(
            forwards=[
                {
                    "port": 1,
                    "protocol": "tcp",
                    "target": "192.168.9.9",
                    "target_port": 1,
                }
            ]
        )
        self.assert_refused_at(
            _violations(outside), "networks.provider.forwards[0].target"
        )
        entry = {
            "port": 1,
            "protocol": "udp",
            "target": "192.168.243.10",
            "target_port": 1,
        }
        duplicate = _profile(forwards=[entry, {**entry, "target_port": 2}])
        self.assert_refused_at(_violations(duplicate), "networks.provider.forwards[1]")
        other_protocol = _profile(forwards=[entry, {**entry, "protocol": "tcp"}])
        self.assertEqual([], _violations(other_protocol))

    def test_a_misplaced_lan_egress_entry_is_refused(self):
        cases = {
            "networks.provider.lan_egress[0].address": (
                "192.168.243.20",
                "10.100.0.9",
                "198.51.100.7",
            ),
        }
        for path, addresses in cases.items():
            for address in addresses:
                with self.subTest(address=address):
                    profile = _profile(
                        lan_egress=[{"address": address, "port": 80, "protocol": "tcp"}]
                    )
                    self.assert_refused_at(_violations(profile), path)
        dns = _profile(
            lan_egress=[{"address": "192.168.1.1", "port": 53, "protocol": "udp"}]
        )
        self.assert_refused_at(_violations(dns), "networks.provider.lan_egress[0].port")

    def test_allowlists_need_a_scope(self):
        unscoped = {"roles": [], "bridges": []}
        for key in ("forwards", "lan_ports", "lan_egress"):
            profile = _profile(scope=unscoped, forwards=[], lan_ports=[], lan_egress=[])
            profile[key] = _profile()[key]
            with self.subTest(key=key):
                self.assert_refused_at(_violations(profile), f"networks.provider.{key}")
        bare = _profile(scope=unscoped, forwards=[], lan_ports=[], lan_egress=[])
        self.assertEqual([], _violations(bare))

    def test_a_mesh_entry_without_a_peer_is_refused(self):
        unknown = _profile(
            mesh=[{"mesh": "wg7", "host": "central", "port": 1, "protocol": "tcp"}]
        )
        self.assert_refused_at(_violations(unknown), "networks.provider.mesh[0].mesh")
        stranger = _profile(
            mesh=[{"mesh": "wg0", "host": "elsewhere", "port": 1, "protocol": "tcp"}]
        )
        self.assert_refused_at(_violations(stranger), "networks.provider.mesh[0].host")

    def test_a_mesh_named_like_the_provider_interface_is_refused(self):
        meshes = {"wg-provider": {**MESHES["wg0"], "name": "wg-provider"}}
        found = _violations(_profile(mesh=[]), meshes=meshes)
        self.assert_refused_at(found, "networks.interfaces[wg-provider]")


class TestPlan(unittest.TestCase):
    def test_the_shipped_profile_scopes_nothing(self):
        shipped = load_yaml_any(f"{ROLE}/{ROLE_FILE_META_NETWORKS}")["provider"]
        self.assertEqual([], _violations(shipped, private_key=""))
        planned = _plan(shipped)
        self.assertFalse(planned["enabled"])
        for key in (
            "scope_v4",
            "scope_ifaces",
            "dns",
            "forwards",
            "mesh",
            "lan_egress",
        ):
            with self.subTest(key=key):
                self.assertEqual([], planned[key])
        declared = load_yaml_any(f"{ROLE}/{ROLE_FILE_VARS_MAIN}")
        enabled = (
            NativeEnvironment(undefined=StrictUndefined)
            .from_string(declared["WIREGUARD_PROVIDER_ENABLED"])
            .render(WIREGUARD_PROVIDER=shipped)
        )
        self.assertIs(
            False, enabled, "the deploy includes 02_provider.yml only when enabled"
        )

    def test_scope_interfaces_are_named_before_they_exist(self):
        planned = _plan(_profile())
        name = planned["bridges"]["web-app-agent"]
        self.assertLessEqual(len(name), 15)
        self.assertTrue(name.startswith("wgs"))
        self.assertEqual(name, bridge_name("web-app-agent"))
        self.assertNotEqual(name, bridge_name("web-app-other"))
        self.assertEqual(sorted([name, "agentbr0"]), planned["scope_ifaces"])

    def test_colliding_bridge_names_are_refused(self):
        profile = _profile(
            scope={"roles": ["web-app-agent", "web-app-other"], "bridges": []},
            forwards=[],
        )
        subnets = {**ROLE_SUBNETS, "web-app-other": "192.168.102.0/24"}
        self.assertEqual([], _violations(profile, role_subnets=subnets))
        with mock.patch.object(
            wireguard_provider, "bridge_name", lambda _: "wgscollision0"
        ):
            found = _violations(profile, role_subnets=subnets)
            self.assertTrue(any("web-app-other" in finding for finding in found), found)
            with self.assertRaises(ValueError):
                plan(profile, meshes=MESHES, role_subnets=subnets, local_v4=LOCAL_V4)

    def test_the_plan_merges_role_subnets_and_bridges(self):
        planned = _plan(_profile())
        self.assertEqual(["192.168.101.0/24", "192.168.243.0/24"], planned["scope_v4"])
        self.assertEqual(["192.168.243.10 . tcp . 51413"], planned["forward_elements"])
        self.assertEqual(["192.168.1.20 . tcp . 8123"], planned["lan_egress"])
        self.assertEqual({"tcp": [8080], "udp": []}, planned["lan_ports"])
        self.assertEqual(LOCAL_V4, planned["local_v4"])

    def test_a_disabled_profile_plans_nothing_even_with_a_scope(self):
        planned = _plan(_profile(enabled=False))
        self.assertEqual([], planned["scope_v4"])
        self.assertEqual([], planned["forward_elements"])


def _central_hostvars() -> dict:
    return {
        "central": {
            "applications": {
                "svc-net-wireguard": {
                    "networks": {
                        "interfaces": [
                            {"name": "wg0", "host": "central", "address": "10.100.0.99"}
                        ]
                    }
                }
            }
        }
    }


def _foreign_peer_address(_meshes, mesh, host) -> str:
    interfaces = _central_hostvars()[host]["applications"]["svc-net-wireguard"][
        "networks"
    ]["interfaces"]
    return next(entry["address"] for entry in interfaces if entry["name"] == mesh)


def _resolves_from_own_peers() -> bool:
    planned = _plan(_profile())
    own = MESHES["wg0"]["peers"][0]["address"]
    return [rule["address"] for rule in planned["mesh"]] == [own]


class TestMeshEntries(unittest.TestCase):
    def test_mesh_entries_resolve_from_own_peers(self):
        planned = _plan(_profile())
        self.assertEqual(
            [
                {
                    "interface": "wg0",
                    "address": "10.100.0.1",
                    "protocol": "tcp",
                    "port": 4000,
                }
            ],
            planned["mesh"],
        )
        self.assertEqual(["wg0"], planned["mesh_ifaces"])
        self.assertTrue(_resolves_from_own_peers())

    def test_the_peer_check_catches_a_foreign_hostvars_read(self):
        with mock.patch.object(
            wireguard_provider, "peer_address", _foreign_peer_address
        ):
            self.assertFalse(_resolves_from_own_peers())


if __name__ == "__main__":
    unittest.main()
