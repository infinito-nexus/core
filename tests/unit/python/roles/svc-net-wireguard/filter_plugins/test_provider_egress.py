import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from . import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT
    / "roles"
    / "svc-net-wireguard"
    / "filter_plugins"
    / "provider_egress.py"
)

PROFILE = {
    "enabled": True,
    "address": "10.150.20.30/32",
    "public_key": "A" * 43 + "=",
    "endpoint": {"host": "vpn.example.org", "port": 1637},
    "allowed_ips": ["0.0.0.0/0"],
    "dns": ["10.128.0.1"],
    "scope": {
        "roles": [],
        "bridges": [{"name": "agentbr0", "subnet": "192.168.243.0/24"}],
    },
    "forwards": [],
    "lan_ports": [],
    "lan_egress": [],
    "mesh": [],
}


def _filters() -> dict:
    spec = importlib.util.spec_from_file_location("provider_egress_plugin", PLUGIN)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()


def _violations(**overrides) -> list[str]:
    arguments = {
        "private_key": "A" * 43 + "=",
        "preshared_key": "",
        "interface": "wg-provider",
        "meshes": None,
        "role_subnets": None,
        "mesh_pool": "10.100.0.0/16",
        "internal_cidrs": ["10.0.0.0/8", "192.168.0.0/16"],
        "dns_port": "53",
    }
    arguments.update(overrides)
    return _filters()["provider_violations"](PROFILE, **arguments)


class TestProviderEgressFilters(unittest.TestCase):
    def test_violations_take_the_play_values_as_ansible_hands_them_over(self):
        self.assertEqual([], _violations())
        self.assertTrue(_violations(private_key=""))

    def test_the_plan_of_a_valid_profile_renders(self):
        planned = _filters()["provider_plan"](
            PROFILE, meshes=None, role_subnets=None, local_v4=("10.0.0.0/8",)
        )
        self.assertEqual(["192.168.243.0/24"], planned["scope_v4"])

    def test_a_plan_over_a_broken_profile_is_a_filter_error(self):
        broken = {**PROFILE, "scope": {"roles": ["web-app-x"], "bridges": []}}
        with self.assertRaises(AnsibleFilterError):
            _filters()["provider_plan"](broken, meshes={}, role_subnets={}, local_v4=[])


if __name__ == "__main__":
    unittest.main()
