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
HOTPLUG_FILTERS = INCUS_HELPERS.HOTPLUG_FILTERS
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
HOTPLUG = "restricted.devices.unix-hotplug"


def _container(hotplug: object, gid: object = None) -> dict:
    devices = {} if hotplug is None else {"hotplug": hotplug}
    if gid is not None:
        devices["gid"] = gid
    return {**PI, "devices": devices}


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
    "a bare string": {"pi": _container("05e3:0011")},
    "uppercase id": {"pi": _container(["05E3:0011"])},
    "no product": {"pi": _container(["05e3"])},
    "hotplug on a vm": {"pi": {**_container(["05e3:0011"]), "type": "virtual-machine"}},
}


class TestInstanceHotplug(unittest.TestCase):
    def test_each_usb_id_lands_as_unix_hotplug_and_opens_the_restriction(self):
        devices, project = _applied(_container(["05e3:0011", "1d6b:b206"], gid=44))
        self.assertEqual(
            [devices["hotplug0"], devices["hotplug1"]],
            [
                {
                    "type": "unix-hotplug",
                    "vendorid": "05e3",
                    "productid": "0011",
                    "gid": "44",
                },
                {
                    "type": "unix-hotplug",
                    "vendorid": "1d6b",
                    "productid": "b206",
                    "gid": "44",
                },
            ],
        )
        self.assertEqual(project[HOTPLUG], "allow")

    def test_without_hotplug_the_restriction_blocks(self):
        devices, project = _applied(_container(None))
        self.assertFalse(any(name.startswith("hotplug") for name in devices))
        self.assertEqual(project[HOTPLUG], "block")

    def test_each_invalid_hotplug_is_refused_before_any_change(self):
        for case, instances in INVALID_DECLARATIONS.items():
            with self.subTest(case):
                self.assertFalse(holds(INVALID, {"INCUS_INSTANCES": instances}))

    def test_a_valid_hotplug_passes(self):
        self.assertTrue(
            holds(INVALID, {"INCUS_INSTANCES": {"pi": _container(["05e3:0011"])}})
        )

    def test_the_renderer_raises_on_an_invalid_hotplug(self):
        with self.assertRaises(AnsibleFilterError):
            HOTPLUG_FILTERS.incus_hotplug_devices("pi", _container(["xyz"]))


if __name__ == "__main__":
    unittest.main()
