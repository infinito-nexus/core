from __future__ import annotations

import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from . import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT / "roles" / "web-app-nodered" / "filter_plugins" / "active_syncs.py"
)

_spec = importlib.util.spec_from_file_location("active_syncs", PLUGIN)
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)

active_syncs = _mod.active_syncs
sync_hosts = _mod.sync_hosts

A = "web-app-a"
B = "web-app-b"


def _owner(syncs: dict, enabled: bool = True) -> dict:
    return {"services": {"nodered": {"enabled": enabled, "syncs": syncs}}}


class TestActiveSyncs(unittest.TestCase):
    def setUp(self) -> None:
        self.sync = {"enabled": True, "partner": B, "interval_seconds": 60}
        self.applications = {A: _owner({"a-b": self.sync}), B: {}}

    def test_a_sync_is_active_with_both_applications(self) -> None:
        found = active_syncs(self.applications, [B, A, "web-app-c"])
        self.assertEqual(
            found,
            [
                {
                    "id": "a-b",
                    "owner": A,
                    "partner": B,
                    "peers": [],
                    "settings": {"interval_seconds": 60},
                }
            ],
        )

    def test_another_application_the_rules_call_is_named_and_no_setting(self) -> None:
        self.sync["peers"] = ["web-app-c"]
        [found] = active_syncs(self.applications, [A, B, "web-app-c"])
        self.assertEqual(found["peers"], ["web-app-c"])
        self.assertEqual(found["settings"], {"interval_seconds": 60})

    def test_another_application_on_another_host_is_not_named(self) -> None:
        self.sync["peers"] = ["web-app-c"]
        [found] = active_syncs(self.applications, [A, B])
        self.assertEqual(found["peers"], [])

    def test_it_is_not_active_without_one_of_them(self) -> None:
        self.assertEqual(active_syncs(self.applications, [A]), [])
        self.assertEqual(active_syncs(self.applications, [B]), [])

    def test_a_role_no_inventory_names_belongs_to_every_host(self) -> None:
        applications = {"sys-ctl-x": self.applications[A]}
        found = active_syncs(applications, [B])
        self.assertEqual([sync["owner"] for sync in found], ["sys-ctl-x"])
        self.assertEqual(active_syncs(applications, [A]), [])

    def test_it_is_not_active_while_its_setting_is_off(self) -> None:
        self.sync["enabled"] = False
        self.assertEqual(active_syncs(self.applications, [A, B]), [])

    def test_it_is_not_active_while_the_owner_does_not_use_the_engine(self) -> None:
        self.applications[A] = _owner({"a-b": self.sync}, enabled=False)
        self.assertEqual(active_syncs(self.applications, [A, B]), [])

    def test_a_missing_partner_is_a_fault(self) -> None:
        del self.sync["partner"]
        with self.assertRaisesRegex(AnsibleFilterError, "a-b names no partner"):
            active_syncs(self.applications, [A, B])

    def test_two_owners_cannot_declare_the_same_sync(self) -> None:
        self.applications[B] = _owner({"a-b": {**self.sync, "partner": A}})
        with self.assertRaisesRegex(AnsibleFilterError, f"{A} and by {B}"):
            active_syncs(self.applications, [A, B])


class TestSyncHosts(unittest.TestCase):
    def test_every_name_of_every_application_a_sync_calls_is_found_once(self) -> None:
        domains = {
            A: ["a.example", "a.onion"],
            B: {"web": "b.onion", "api": "api.b.onion"},
            "web-app-c": "c.onion",
            "web-app-d": ["d.onion"],
        }
        syncs = [
            {"owner": A, "partner": B, "peers": ["web-app-c"]},
            {"owner": "sys-ctl-x", "partner": A, "peers": []},
        ]
        self.assertEqual(
            sync_hosts(syncs, domains),
            ["a.example", "a.onion", "api.b.onion", "b.onion", "c.onion"],
        )

    def test_without_a_sync_nothing_is_called(self) -> None:
        self.assertEqual(sync_hosts([], {A: ["a.example"]}), [])


if __name__ == "__main__":
    unittest.main()
