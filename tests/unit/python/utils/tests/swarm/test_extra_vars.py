# covers: ansible.cfg
from __future__ import annotations

import json
import unittest
import unittest.mock

from utils.tests.swarm import extra_vars

ROUND_OVERRIDES = {
    "applications": {
        "web-app-erpnext": {"services": {"backup": {"remote": ["10.0.0.2"]}}}
    },
    "users": {"administrator": {"authorized_keys": ["ssh-ed25519 AAAA"]}},
    "STORAGE_CONSTRAINED": False,
}


class TestInventoryExtraVars(unittest.TestCase):
    def test_unset_or_empty_variable_keeps_the_round_overrides(self):
        for env in ({}, {"INFINITO_INVENTORY_EXTRA_VARS": ""}):
            with unittest.mock.patch.dict(extra_vars.os.environ, env, clear=True):
                self.assertEqual(
                    extra_vars.with_extra_vars(ROUND_OVERRIDES), ROUND_OVERRIDES
                )

    def test_nested_app_switch_merges_beside_the_round_overrides(self):
        extra = {
            "applications": {
                "web-app-erpnext": {"services": {"erpnext": {"server_scripts": True}}}
            },
            "STORAGE_CONSTRAINED": True,
        }
        with unittest.mock.patch.dict(
            extra_vars.os.environ,
            {"INFINITO_INVENTORY_EXTRA_VARS": json.dumps(extra)},
            clear=True,
        ):
            merged = extra_vars.with_extra_vars(ROUND_OVERRIDES)
        self.assertEqual(
            merged["applications"]["web-app-erpnext"]["services"],
            {"backup": {"remote": ["10.0.0.2"]}, "erpnext": {"server_scripts": True}},
        )
        self.assertEqual(merged["users"], ROUND_OVERRIDES["users"])
        self.assertTrue(merged["STORAGE_CONSTRAINED"])

    def test_a_non_object_variable_fails_loud(self):
        with (
            unittest.mock.patch.dict(
                extra_vars.os.environ,
                {"INFINITO_INVENTORY_EXTRA_VARS": "[]"},
                clear=True,
            ),
            self.assertRaises(SystemExit),
        ):
            extra_vars.with_extra_vars(ROUND_OVERRIDES)


class TestIpFlavor(unittest.TestCase):
    def _with_flavor(self, env: dict) -> dict:
        with unittest.mock.patch.dict(extra_vars.os.environ, env, clear=True):
            return extra_vars.with_ip_flavor(ROUND_OVERRIDES)

    def test_legacy_keeps_the_repository_families(self):
        self.assertEqual(
            self._with_flavor({"INFINITO_IP_FLAVOR": "legacy"}), ROUND_OVERRIDES
        )

    def test_standard_bakes_both_families_ipv6_first(self):
        merged = self._with_flavor({"INFINITO_IP_FLAVOR": "standard"})
        self.assertEqual(merged["NETWORK_IP_FAMILIES"], ["ipv6", "ipv4"])
        self.assertEqual(merged["applications"], ROUND_OVERRIDES["applications"])

    def test_an_unknown_flavor_stops_the_drill(self):
        with self.assertRaisesRegex(SystemExit, "'Standard'"):
            self._with_flavor({"INFINITO_IP_FLAVOR": "Standard"})

    def test_an_unset_flavor_stops_the_drill(self):
        with self.assertRaisesRegex(SystemExit, "INFINITO_IP_FLAVOR"):
            self._with_flavor({})

    def test_a_switch_bakes_the_flavor_it_starts_from(self):
        lab = {"INFINITO_IP_FLAVOR": "standard"}
        self.assertEqual(
            self._with_flavor(
                {
                    **lab,
                    "INFINITO_IP_FLAVOR_FROM": "legacy",
                    "INFINITO_IP_FLAVOR_TO": "standard",
                }
            ),
            ROUND_OVERRIDES,
        )
        merged = self._with_flavor(
            {
                **lab,
                "INFINITO_IP_FLAVOR_FROM": "standard",
                "INFINITO_IP_FLAVOR_TO": "legacy",
            }
        )
        self.assertEqual(merged["NETWORK_IP_FAMILIES"], ["ipv6", "ipv4"])


class TestIpFlavorSwitch(unittest.TestCase):
    def setUp(self) -> None:
        self.lab = {"INFINITO_IP_FLAVOR": "standard"}

    def _switch(self, env: dict) -> tuple[str, str]:
        with unittest.mock.patch.dict(extra_vars.os.environ, env, clear=True):
            return extra_vars.ip_flavor_switch()

    def _args(self, env: dict) -> list[str]:
        with unittest.mock.patch.dict(extra_vars.os.environ, env, clear=True):
            return extra_vars.ip_flavor_switch_args()

    def test_no_switch_when_both_ends_are_unset_or_empty(self):
        for env in (
            {},
            {"INFINITO_IP_FLAVOR_FROM": "", "INFINITO_IP_FLAVOR_TO": ""},
        ):
            self.assertEqual(self._switch({**self.lab, **env}), ("", ""))
            self.assertEqual(self._args({**self.lab, **env}), [])

    def test_a_switch_to_standard_migrates_to_both_families(self):
        env = {
            **self.lab,
            "INFINITO_IP_FLAVOR_FROM": "legacy",
            "INFINITO_IP_FLAVOR_TO": "standard",
        }
        self.assertEqual(self._switch(env), ("legacy", "standard"))
        args = self._args(env)
        self.assertEqual(args[:2], ["--migrate", "-e"])
        self.assertEqual(json.loads(args[2]), {"NETWORK_IP_FAMILIES": ["ipv6", "ipv4"]})

    def test_a_switch_to_legacy_migrates_to_ipv4_alone(self):
        args = self._args(
            {
                **self.lab,
                "INFINITO_IP_FLAVOR_FROM": "standard",
                "INFINITO_IP_FLAVOR_TO": "legacy",
            }
        )
        self.assertEqual(json.loads(args[2]), {"NETWORK_IP_FAMILIES": ["ipv4"]})

    def test_one_end_alone_stops_the_drill(self):
        with self.assertRaisesRegex(SystemExit, "INFINITO_IP_FLAVOR_TO"):
            self._switch({**self.lab, "INFINITO_IP_FLAVOR_FROM": "legacy"})
        with self.assertRaisesRegex(SystemExit, "INFINITO_IP_FLAVOR_FROM"):
            self._switch({**self.lab, "INFINITO_IP_FLAVOR_TO": "legacy"})

    def test_a_switch_to_the_same_flavor_stops_the_drill(self):
        with self.assertRaisesRegex(SystemExit, "two flavors"):
            self._switch(
                {
                    **self.lab,
                    "INFINITO_IP_FLAVOR_FROM": "standard",
                    "INFINITO_IP_FLAVOR_TO": "standard",
                }
            )

    def test_a_switch_on_a_legacy_lab_stops_the_drill(self):
        with self.assertRaisesRegex(SystemExit, "dual-stack lab"):
            self._switch(
                {
                    "INFINITO_IP_FLAVOR": "legacy",
                    "INFINITO_IP_FLAVOR_FROM": "legacy",
                    "INFINITO_IP_FLAVOR_TO": "standard",
                }
            )

    def test_an_unknown_end_stops_the_drill(self):
        with self.assertRaisesRegex(SystemExit, "'Legacy'"):
            self._switch(
                {
                    **self.lab,
                    "INFINITO_IP_FLAVOR_FROM": "Legacy",
                    "INFINITO_IP_FLAVOR_TO": "standard",
                }
            )


if __name__ == "__main__":
    unittest.main()
