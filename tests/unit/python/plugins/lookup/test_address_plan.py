# covers: plugins/lookup/address_plan.py utils/__init__.py utils/cache/__init__.py utils/cache/yaml.py utils/networks/__init__.py utils/networks/address.py utils/networks/plan.py utils/networks/ula.py
import importlib.util
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from . import PROJECT_ROOT

ULA = "fd3c:9a51:7e02::/48"


def _load_module():
    path = PROJECT_ROOT / "plugins/lookup/address_plan.py"
    spec = importlib.util.spec_from_file_location("lookup_address_plan", str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class AddressPlanLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def _run(self, terms, ula=ULA, pool="10.192.0.0/12"):
        lookup = self.mod.LookupModule()
        lookup._templar = mock.MagicMock()
        lookup._templar.template.side_effect = lambda text: {
            "{{ NETWORK_PRIVATE_CIDRS.role }}": "10.192.0.0/12"
        }[str(text)]
        return lookup.run(
            list(terms),
            variables={"NETWORK_ULA_PREFIX": ula, "NETWORK_ROLE_INDEX_POOL": pool},
        )

    def test_a_role_index_maps_to_both_families(self):
        self.assertEqual(
            self._run(["role", 5, 24]),
            [{"ipv4": "10.192.5.0/24", "ipv6": "fd3c:9a51:7e02:5::/64"}],
        )

    def test_without_a_prefixlen_a_role_takes_its_whole_slot(self):
        self.assertEqual(
            self._run(["role", 5]),
            [{"ipv4": "10.192.5.0/24", "ipv6": "fd3c:9a51:7e02:5::/64"}],
        )

    def test_a_longer_prefix_keeps_its_slot(self):
        self.assertEqual(self._run(["role", 7, 28])[0]["ipv4"], "10.192.7.0/28")

    def test_a_templated_pool_is_rendered(self):
        self.assertEqual(
            self._run(["role", 1, 24], pool="{{ NETWORK_PRIVATE_CIDRS.role }}")[0][
                "ipv4"
            ],
            "10.192.1.0/24",
        )

    def test_legacy_without_a_ula_yields_ipv4_only(self):
        self.assertEqual(
            self._run(["role", 5, 24], ula=""),
            [{"ipv4": "10.192.5.0/24", "ipv6": ""}],
        )
        self.assertEqual(self._run(["blocks"], ula=""), [{}])

    def test_the_blocks_of_decision_5(self):
        self.assertEqual(
            self._run(["blocks"])[0],
            {
                "role": "fd3c:9a51:7e02::/52",
                "docker": "fd3c:9a51:7e02:1000::/52",
                "swarm": "fd3c:9a51:7e02:2000::/56",
                "wireguard": "fd3c:9a51:7e02:2100::/56",
                "nested_docker": "fd3c:9a51:7e02:2200::/56",
            },
        )

    def test_the_swarm_gwbridge_takes_the_first_64_of_the_swarm_block(self):
        self.assertEqual(self._run(["swarm_gwbridge"]), ["fd3c:9a51:7e02:2000::/64"])

    def test_legacy_without_a_ula_has_no_swarm_gwbridge(self):
        self.assertEqual(self._run(["swarm_gwbridge"], ula=""), [""])

    def test_bad_input_fails_loudly(self):
        for terms, ula in (
            (["role", 4096, 24], ULA),
            (["role", "5", 24], ULA),
            (["role", 5, 23], ULA),
            (["role", 5, 24], "fd00::/48"),
            (["blocks"], "fd3c:9a51::/32"),
            (["swarm_gwbridge"], "fd00::/48"),
            (["swarm_gwbridge", 1], ULA),
            (["role"], ULA),
            (["role", 5, 24, 1], ULA),
            (["subnets"], ULA),
            ([], ULA),
        ):
            with self.subTest(terms=terms, ula=ula), self.assertRaises(AnsibleError):
                self._run(terms, ula=ula)

    def test_an_undefined_variable_fails_loudly(self):
        lookup = self.mod.LookupModule()
        lookup._templar = mock.MagicMock()
        with self.assertRaises(AnsibleError):
            lookup.run(
                ["blocks"], variables={"NETWORK_ROLE_INDEX_POOL": "10.192.0.0/12"}
            )


if __name__ == "__main__":
    unittest.main()
