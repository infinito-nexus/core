from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from ansible.errors import AnsibleFilterError

from tests.utils.ansible_assert import assert_task
from utils.cache.yaml import load_yaml_any

_SPEC = importlib.util.spec_from_file_location(
    "svc_virt_incus_test_helpers", Path(__file__).parents[1] / "_incus.py"
)
INCUS_HELPERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(INCUS_HELPERS)
INCUS = INCUS_HELPERS.INCUS
PI = INCUS_HELPERS.PI
ROLE = INCUS_HELPERS.ROLE
WIFI_FILTERS = INCUS_HELPERS.WIFI_FILTERS
evaluate = INCUS_HELPERS.evaluate
holds = INCUS_HELPERS.holds

INVALID = assert_task(
    ROLE / "tasks" / "00_core.yml", "🛑 Refuse an invalid persistent instance"
)
RENDER = next(
    task
    for task in load_yaml_any(str(ROLE / "tasks" / "instances" / "apply.yml"))
    if task["name"].startswith("🧾 Render")
)["ansible.builtin.set_fact"]
NIC = "restricted.devices.nic"
NETWORKS = "restricted.networks.access"
OTHER_IP = "192.168.244.11"
WLAN = {"type": "nic", "nictype": "physical", "parent": "wlan0", "name": "wlan0"}


def _container(wifi: object) -> dict:
    return {**PI, "devices": {} if wifi is None else {"wifi": wifi}}


def _neighbour(wifi: object) -> dict:
    return {**_container(wifi), "ipv4": OTHER_IP}


def _applied(declared: dict) -> tuple[dict, dict]:
    scope = {
        "svc_virt_incus_home_name": "pi",
        "svc_virt_incus_instance": {"key": "pi", "value": declared},
        "INCUS_INSTANCE_NETWORK": INCUS["instance_network"],
        "INCUS_STORAGE_POOL": INCUS["storage_pool"],
    }
    return (
        evaluate(RENDER["svc_virt_incus_home_devices"], scope),
        evaluate(RENDER["svc_virt_incus_home_project_config"], scope),
    )


INVALID_DECLARATIONS = {
    "no interface name": {"pi": _container("wlan 0")},
    "list instead of a name": {"pi": _container(["wlan0"])},
    "wifi on a vm": {"pi": {**_container("wlan0"), "type": "virtual-machine"}},
    "one interface twice": {
        "pi": _container("wlan0"),
        "cam": _neighbour("wlan0"),
    },
}


class TestInstanceWifi(unittest.TestCase):
    def test_the_wifi_lands_as_a_physical_nic_and_opens_the_nic_restriction(self):
        devices, project = _applied(_container("wlan0"))
        self.assertEqual(devices["wifi"], WLAN)
        self.assertEqual(project[NIC], "allow")
        self.assertEqual(
            project[NETWORKS], f"{INCUS['instance_network']['name']},wlan0"
        )

    def test_without_wifi_the_project_stays_on_managed_nics(self):
        devices, project = _applied(_container(None))
        self.assertNotIn("wifi", devices)
        self.assertEqual(project[NIC], "managed")
        self.assertEqual(project[NETWORKS], INCUS["instance_network"]["name"])

    def test_each_invalid_wifi_is_refused_before_any_change(self):
        for case, instances in INVALID_DECLARATIONS.items():
            with self.subTest(case):
                self.assertFalse(holds(INVALID, {"INCUS_INSTANCES": instances}))

    def test_a_valid_wifi_passes(self):
        instances = {
            "pi": _container("wlan0"),
            "cam": _neighbour("wlx00c0ca"),
        }
        self.assertTrue(holds(INVALID, {"INCUS_INSTANCES": instances}))
        self.assertEqual(
            WIFI_FILTERS.incus_wifi_interfaces(instances), ["wlan0", "wlx00c0ca"]
        )

    def test_the_renderer_raises_on_an_invalid_wifi(self):
        with self.assertRaises(AnsibleFilterError):
            WIFI_FILTERS.incus_wifi_devices("pi", _container("WLAN0"))


if __name__ == "__main__":
    unittest.main()
