from __future__ import annotations

import importlib.util
import unittest

from ansible.errors import AnsibleFilterError
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from tests.utils.ansible_assert import assert_task, evaluate, holds
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-proxmox"
_SPEC = importlib.util.spec_from_file_location(
    "proxmox_role_filters", ROLE / "filter_plugins" / "proxmox_cohosted.py"
)
_FILTERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_FILTERS)
proxmox_cohosted = _FILTERS.proxmox_cohosted
proxmox_package_pins = _FILTERS.proxmox_package_pins

SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES), default_if_missing={})
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
DOCKERFILE = read_text(str(ROLE / "templates" / "Dockerfile.j2"))
TASKS = ROLE / "tasks" / "00_core.yml"
TASK_LIST = load_yaml_any(str(TASKS), default_if_missing=[])
GUARD = ROLE / "tasks" / "utils" / "stack" / "guard.yml"
PROXMOX = SERVICES["proxmox"]
SSO_GATE = assert_task(
    GUARD, "🛑 Refuse to serve the hypervisor UI without the SSO group gate"
)
NO_ONION = assert_task(
    GUARD, "🛑 Refuse to publish the hypervisor UI on an onion address"
)
COHOST = assert_task(
    GUARD,
    "🛑 Refuse a container flavor host shared with identity, gateway or vault",
)


def _sso(group_names: list[str], groups: dict) -> bool:
    expression = SERVICES["sso"]["enabled"].strip()[2:-2]
    return bool(evaluate(expression, {"group_names": group_names, "groups": groups}))


class TestImage(unittest.TestCase):
    def test_every_package_is_pinned_or_the_build_refuses(self):
        packages = PROXMOX["ve"]["packages"]
        self.assertEqual(
            set(packages), {"pve-manager", "pve-cluster", "pve-qemu-kvm", "qemu-server"}
        )
        self.assertRegex(str(packages["pve-manager"]), r"^\d+\.\d+\.\d+$")
        self.assertEqual(
            proxmox_package_pins({"b": "", "a": "1.0"}), "a=1.0 b=", "unpinned keeps ="
        )
        self.assertIn("grep -Eq '^[a-z0-9][a-z0-9.+-]*=[0-9A-Za-z.+~:-]+$'", DOCKERFILE)
        self.assertIn(
            "install -y --no-install-recommends ${PROXMOX_PACKAGES}", DOCKERFILE
        )

    def test_a_version_outside_the_debian_alphabet_is_refused(self):
        for version in ("9.1.1 evil-pkg", "9.1.1;rm", "9.1.1\nevil", "$(id)"):
            with self.assertRaises(AnsibleFilterError, msg=repr(version)):
                proxmox_package_pins({"pve-manager": version})
        self.assertEqual(
            proxmox_package_pins({"a": "1:2.0~rc1+deb13-1"}), "a=1:2.0~rc1+deb13-1"
        )

    def test_no_subscription_workaround(self):
        for needle in (
            "proxmoxlib.js",
            "No valid subscription",
            "subscription.js",
            "sed ",
        ):
            self.assertNotIn(needle, DOCKERFILE)


HOSTVARS = {
    "pve": {"ansible_host": "10.0.0.5"},
    "idp": {"ansible_host": "10.0.0.6"},
    "idp-alias": {"ansible_host": "10.0.0.5"},
}


class TestSeparateHost(unittest.TestCase):
    def _peers(self, groups: dict) -> list[str]:
        return proxmox_cohosted(
            VARS["PROXMOX_EXCLUSIVE_PEERS"], "pve", groups, HOSTVARS
        )

    def _holds(self, peers: list[str], flavor: str) -> bool:
        return holds(
            COHOST, {"PROXMOX_COHOSTED_PEERS": peers, "PROXMOX_FLAVOR": flavor}
        )

    def test_vars_use_the_address_aware_filter(self):
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters["proxmox_cohosted"] = proxmox_cohosted
        peers = env.from_string(VARS["PROXMOX_COHOSTED_PEERS"]).render(
            PROXMOX_EXCLUSIVE_PEERS=VARS["PROXMOX_EXCLUSIVE_PEERS"],
            inventory_hostname="pve",
            groups={"web-app-keycloak": ["idp-alias"], "svc-ai-litellm": ["idp"]},
            hostvars=HOSTVARS,
        )
        self.assertEqual(peers, ["web-app-keycloak"])

    def test_dedicated_host_passes(self):
        peers = self._peers({"web-app-proxmox": ["pve"], "web-app-keycloak": ["idp"]})
        self.assertEqual(peers, [])
        self.assertTrue(self._holds(peers, "container"))

    def test_each_exclusive_peer_in_own_groups_is_refused(self):
        for peer in ("web-app-keycloak", "svc-ai-litellm", "web-app-openbao"):
            peers = self._peers({"web-app-proxmox": ["pve"], peer: ["pve"]})
            self.assertEqual(peers, [peer])
            self.assertFalse(self._holds(peers, "container"), peer)

    def test_peer_on_another_inventory_name_of_the_same_machine_is_refused(self):
        peers = self._peers({"web-app-keycloak": ["idp-alias"]})
        self.assertEqual(peers, ["web-app-keycloak"])
        self.assertFalse(self._holds(peers, "container"))

    def test_other_spellings_of_the_same_machine_are_refused(self):
        for pve, idp in (
            ({"ansible_host": "localhost"}, {"ansible_host": "127.0.0.1"}),
            ({"ansible_host": "::1"}, {"ansible_host": "0:0:0:0:0:0:0:1"}),
            ({"ansible_host": "2001:db8::5"}, {"ansible_host": "2001:DB8:0::5"}),
            (
                {"ansible_host": "Host.Example.com"},
                {"ansible_host": "host.example.com"},
            ),
            (
                {"ansible_host": "host.example.com"},
                {"ansible_host": "host.example.com."},
            ),
            ({"ansible_connection": "local"}, {"ansible_connection": "local"}),
            ({"ansible_connection": "local"}, {"ansible_host": "127.0.0.1"}),
        ):
            found = proxmox_cohosted(
                VARS["PROXMOX_EXCLUSIVE_PEERS"],
                "pve",
                {"web-app-keycloak": ["idp"]},
                {"pve": pve, "idp": idp},
            )
            self.assertEqual(found, ["web-app-keycloak"], (pve, idp))

    def test_different_addresses_stay_separate(self):
        found = proxmox_cohosted(
            VARS["PROXMOX_EXCLUSIVE_PEERS"],
            "pve",
            {"web-app-keycloak": ["idp"]},
            {
                "pve": {"ansible_host": "2001:db8::5"},
                "idp": {"ansible_host": "2001:db8::6"},
            },
        )
        self.assertEqual(found, [])

    def test_the_vm_flavor_accepts_the_peers(self):
        self.assertTrue(self._holds(["web-app-keycloak"], "vm"))


class TestGates(unittest.TestCase):
    def test_sso_turns_on_when_keycloak_runs_on_another_host(self):
        self.assertTrue(_sso(["web-app-proxmox"], {"web-app-keycloak": ["idp"]}))
        self.assertTrue(_sso(["web-app-proxmox", "web-app-keycloak"], {}))
        self.assertFalse(_sso(["web-app-proxmox"], {"web-app-keycloak": []}))
        self.assertFalse(_sso(["web-app-proxmox"], {}))
        self.assertEqual(SERVICES["sso"]["enabled"], SERVICES["sso"]["shared"])

    def test_deploy_without_the_sso_gate_is_refused(self):
        self.assertFalse(holds(SSO_GATE, {"PROXMOX_SSO_ENABLED": False}))
        self.assertTrue(holds(SSO_GATE, {"PROXMOX_SSO_ENABLED": True}))
        self.assertIn("services.sso.enabled", VARS["PROXMOX_SSO_ENABLED"])

    def test_onion_exposure_is_refused(self):
        self.assertFalse(holds(NO_ONION, {"PROXMOX_TOR_ENABLED": True}))
        self.assertTrue(holds(NO_ONION, {"PROXMOX_TOR_ENABLED": False}))
        self.assertIn("services.tor.enabled", VARS["PROXMOX_TOR_ENABLED"])


class TestHostChecks(unittest.TestCase):
    def test_the_guest_agent_storage_follows_the_vm_flavor(self):
        for is_vm, storage in ((True, PROXMOX["workspaces"]["storage"]), (False, "")):
            scope = {
                "PROXMOX_IS_VM": is_vm,
                "PROXMOX_WORKSPACES": PROXMOX["workspaces"],
            }
            self.assertEqual(
                evaluate(VARS["PROXMOX_GUEST_AGENT_STORAGE"][2:-2], scope), storage
            )

    def test_a_first_deploy_reads_nothing_before_the_check(self):
        names = [task.get("name", "") for task in TASK_LIST]
        read = TASK_LIST[
            names.index(
                "🔍 Read what the running Proxmox VE of {{ application_id }} already holds"
            )
        ]
        gate = read["block"][1]["when"]
        for stdout, runs in (("", False), ("false\n", False), ("true\n", True)):
            with self.subTest(stdout=stdout):
                self.assertIs(
                    evaluate(gate, {"web_app_proxmox_running": {"stdout": stdout}}),
                    runs,
                )


if __name__ == "__main__":
    unittest.main()
