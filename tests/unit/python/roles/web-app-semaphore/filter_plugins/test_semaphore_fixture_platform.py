# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import base64
import importlib.util
import tempfile
import unittest
from pathlib import Path

from ansible._internal._datatag._tags import Origin
from ansible.errors import AnsibleFilterError
from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.vars.manager import VariableManager
from yaml.representer import RepresenterError

from utils.cache.domains import node_onion_of
from utils.cache.yaml import dump_yaml_str, load_yaml_str
from utils.networks.mesh import interfaces
from utils.networks.reachability import tor_serves_host

from . import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT
    / "roles"
    / "web-app-semaphore"
    / "filter_plugins"
    / "semaphore_fixture_platform.py"
)
HOST = "platform"
TARGET = "target"
CONNECTION = {"ansible_host": "host.docker.internal", "ansible_connection": "ssh"}
LIVE = "LiveValue-must-not-leave"
VAULT = '!vault "$ANSIBLE_VAULT;1.1;AES256\\n3132"'
ADMIN_REF = {
    "openbao": "platform/fixture/platform/users/platform_administrator#password"
}
KNOT_REF = {
    "openbao": "platform/fixture/platform/apps/svc-dns-knot#transfer_tsig_secret"
}
REFERENCES = {
    "users": {"platform_administrator": {"password": ADMIN_REF}},
    "applications": {
        "svc-dns-knot": {"secrets": {"credentials": {"transfer_tsig_secret": KNOT_REF}}}
    },
}


def _load():
    spec = importlib.util.spec_from_file_location("semaphore_fixture_platform", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


platform = _load()

PLATFORM_INVENTORY = dump_yaml_str(
    {
        "all": {
            "children": {
                "web-app-keycloak": {"hosts": {"localhost": {}}},
                "web-app-semaphore": {"hosts": {"localhost": {}}},
                "web-svc-html": {"hosts": {"other": {}}},
            }
        }
    }
)

PLATFORM_HOST_VARS = f"""
ansible_connection: local
ansible_become_password: {VAULT}
DOMAIN_PRIMARY: infinito.example
RUNTIME: dev
users:
  platform_administrator:
    username: administrator
    email: administrator@infinito.example
    password: {VAULT}
  biber:
    username: biber
    password: {LIVE}
applications:
  svc-dns-knot:
    secrets:
      credentials:
        transfer_tsig_secret: {VAULT}
  web-app-keycloak:
    services:
      keycloak:
        organizations:
          enabled: true
    secrets:
      credentials:
        administrator_password: {VAULT}
        nested:
          token: {LIVE}
"""


CONTROLLER_HOST_VARS = """
DOMAIN_PRIMARY: "{{ lookup('env', 'INFINITO_DOMAIN') }}"
RUNTIME: github
networks:
  internet:
    ip4: "{{ lookup('env', 'INFINITO_IP4') }}"
    dns: "{{ lookup('env', 'INFINITO_DNS_IP') }}"
  local:
    subnet: 192.168.0.0/24
API:
  openai:
    api_key: "{{ lookup('env', 'INFINITO_API_OPENAI_KEY') }}"
    model: gpt
"""
PINNED = {
    "DOMAIN_PRIMARY": "pinned.example",
    "networks": {"internet": {"ip4": "10.1.0.2", "dns": "10.1.0.3"}},
}
UNPINNED = ["API.*.api_key"]


def built(
    text=PLATFORM_HOST_VARS, references=REFERENCES, pinned=None, unpinned=UNPINNED
):
    return load_yaml_str(
        platform.semaphore_fixture_host_vars(
            text, references, CONNECTION, pinned or {}, unpinned
        )
    )


def tagged(value):
    if isinstance(value, dict):
        return {tagged(key): tagged(item) for key, item in value.items()}
    if isinstance(value, str):
        return Origin(path="/inventory.yml").tag(value)
    return value


def devices(*hosts):
    return dump_yaml_str(
        {"all": {"children": {"web-svc-html": {"hosts": {h: {} for h in hosts}}}}}
    )


class TestHostVars(unittest.TestCase):
    def test_the_credentials_are_the_references_alone(self):
        host_vars = built()
        self.assertEqual(
            host_vars["users"]["platform_administrator"]["password"], ADMIN_REF
        )
        self.assertNotIn("password", host_vars["users"]["biber"])
        self.assertEqual(
            host_vars["applications"]["svc-dns-knot"]["secrets"],
            {"credentials": {"transfer_tsig_secret": KNOT_REF}},
        )
        self.assertNotIn("secrets", host_vars["applications"]["web-app-keycloak"])

    def test_no_credential_value_and_no_ciphertext_survive(self):
        text = platform.semaphore_fixture_host_vars(
            PLATFORM_HOST_VARS, REFERENCES, CONNECTION, PINNED, UNPINNED
        )
        for leaked in (LIVE, "ANSIBLE_VAULT", "3132"):
            with self.subTest(leaked=leaked):
                self.assertNotIn(leaked, text)

    def test_the_platform_settings_are_kept_and_the_connection_replaced(self):
        host_vars = built()
        self.assertEqual(host_vars["DOMAIN_PRIMARY"], "infinito.example")
        self.assertEqual(
            host_vars["users"]["platform_administrator"]["email"],
            "administrator@infinito.example",
        )
        self.assertTrue(
            host_vars["applications"]["web-app-keycloak"]["services"]["keycloak"][
                "organizations"
            ]["enabled"]
        )
        self.assertEqual(
            {k: v for k, v in host_vars.items() if k.startswith("ansible_")}, CONNECTION
        )

    def test_negative_control_a_vaulted_value_outside_the_credentials_is_refused(self):
        for planted in (
            f"MAILER_TOKEN: {VAULT}\n",
            f"applications:\n  web-app-semaphore:\n    api_token: {VAULT}\n",
            f"users:\n  biber:\n    totp: {VAULT}\n",
        ):
            with (
                self.subTest(planted=planted.splitlines()[0]),
                self.assertRaises(AnsibleFilterError),
            ):
                platform.semaphore_fixture_host_vars(
                    planted, REFERENCES, CONNECTION, PINNED, UNPINNED
                )

    def test_negative_control_secrets_beside_the_credentials_are_refused(self):
        planted = "applications:\n  web-app-keycloak:\n    secrets:\n      tokens:\n        api: x\n"
        with self.assertRaises(AnsibleFilterError):
            platform.semaphore_fixture_host_vars(
                planted, REFERENCES, CONNECTION, PINNED, UNPINNED
            )

    def test_negative_control_a_credential_value_in_the_references_is_refused(self):
        for planted in (
            {"users": {"biber": {"password": LIVE}}},
            {
                "applications": {
                    "svc-dns-knot": {
                        "secrets": {"credentials": {"transfer_tsig_secret": LIVE}}
                    }
                }
            },
        ):
            with self.subTest(planted=planted), self.assertRaises(AnsibleFilterError):
                platform.semaphore_fixture_host_vars(
                    PLATFORM_HOST_VARS, planted, CONNECTION, PINNED, UNPINNED
                )

    def test_references_and_connection_as_ansible_passes_them_dump_like_plain_ones(
        self,
    ):
        self.assertEqual(
            platform.semaphore_fixture_host_vars(
                PLATFORM_HOST_VARS,
                tagged(REFERENCES),
                tagged(CONNECTION),
                tagged(PINNED),
                UNPINNED,
            ),
            platform.semaphore_fixture_host_vars(
                PLATFORM_HOST_VARS, REFERENCES, CONNECTION, PINNED, UNPINNED
            ),
        )

    def test_pinned_values_replace_what_the_controller_environment_would_supply(
        self,
    ):
        host_vars = built(CONTROLLER_HOST_VARS, pinned=PINNED)
        self.assertEqual(host_vars["DOMAIN_PRIMARY"], PINNED["DOMAIN_PRIMARY"])
        self.assertEqual(
            host_vars["networks"],
            {
                "internet": PINNED["networks"]["internet"],
                "local": {"subnet": "192.168.0.0/24"},
            },
        )
        self.assertEqual(host_vars["RUNTIME"], "github")

    def test_an_unpinned_credential_stays_unresolved(self):
        host_vars = built(CONTROLLER_HOST_VARS, pinned=PINNED)
        self.assertEqual(host_vars["API"]["openai"]["model"], "gpt")
        self.assertRegex(
            host_vars["API"]["openai"]["api_key"], platform.ENV_LOOKUP.pattern
        )

    def test_negative_control_an_env_read_without_pin_or_unpinned_entry_is_refused(
        self,
    ):
        cases = {
            "no pins": ({}, UNPINNED, "DOMAIN_PRIMARY"),
            "no unpinned entries": (PINNED, [], "API.openai.api_key"),
        }
        for label, (pinned, unpinned, path) in cases.items():
            with (
                self.subTest(label),
                self.assertRaisesRegex(AnsibleFilterError, path),
            ):
                platform.semaphore_fixture_host_vars(
                    CONTROLLER_HOST_VARS, REFERENCES, CONNECTION, pinned, unpinned
                )

    def test_negative_control_a_credential_value_in_the_pins_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            built(pinned={"users": {"biber": {"password": LIVE}}})


class TestAnsibleTaggedValues(unittest.TestCase):
    def test_negative_control_safe_dump_cannot_represent_a_tagged_string(self):
        with self.assertRaises(RepresenterError) as raised:
            dump_yaml_str({"all": {tagged(HOST): {}}})
        self.assertEqual(raised.exception.args, ("cannot represent an object", HOST))


MANAGER = "web-app-semaphore-swarm-mgr-01"
WORKER = "web-app-semaphore-swarm-wrk-01"
WORKER_2 = "web-app-semaphore-swarm-wrk-02"
SWARM_NODE_LIST = [MANAGER, WORKER, WORKER_2]
NODE_GROUPS = ["svc-swarm-node", "svc-swarm-manager"]
LAB_CONNECTION = {
    "ansible_connection": "docker_cached",
    "ansible_python_interpreter": "/usr/bin/python3",
    "ansible_user": "root",
}
SWARM_INVENTORY = dump_yaml_str(
    {
        "all": {
            "children": {
                "svc-swarm-node": {
                    "hosts": dict.fromkeys(SWARM_NODE_LIST, LAB_CONNECTION)
                },
                "svc-swarm-manager": {"hosts": {MANAGER: LAB_CONNECTION}},
                "svc-storage-nfs-client": {
                    "hosts": dict.fromkeys(SWARM_NODE_LIST, LAB_CONNECTION)
                },
                "svc-storage-nfs-server": {
                    "hosts": {"web-app-semaphore-nfs-server": LAB_CONNECTION}
                },
                "web-app-semaphore": {
                    "hosts": dict.fromkeys(SWARM_NODE_LIST, LAB_CONNECTION)
                },
                "web-app-keycloak": {"hosts": {MANAGER: {}}},
                "web-svc-seaweedfs": {"hosts": {MANAGER: LAB_CONNECTION}},
            }
        }
    }
)
SWARM_NODES = {node: node for node in SWARM_NODE_LIST}
WORKER_CONNECTION = {"ansible_host": "192.168.244.11", "ansible_connection": "ssh"}
WORKER_2_CONNECTION = {"ansible_host": "192.168.244.12", "ansible_connection": "ssh"}
SWARM_CONNECTIONS = {WORKER: WORKER_CONNECTION, WORKER_2: WORKER_2_CONNECTION}


def compose_workspaces(nodes=None):
    return platform.semaphore_fixture_workspaces(
        PLATFORM_INVENTORY, nodes or {"localhost": HOST}, "localhost", NODE_GROUPS, {}
    )


def swarm_workspaces(node_groups=NODE_GROUPS, nodes=SWARM_NODES):
    return load_yaml_str(
        platform.semaphore_fixture_workspaces(
            SWARM_INVENTORY, nodes, MANAGER, node_groups, SWARM_CONNECTIONS
        )
    )


def workers_outside_node_groups(loaded):
    """Args:
    loaded: a parsed Workspaces inventory.

    Returns:
        Every ``group: worker`` pair that puts a worker into a group beside
        the node groups, where a workspace role would run on it.
    """
    return sorted(
        f"{group}: {host}"
        for group, body in loaded["all"]["children"].items()
        if group not in NODE_GROUPS
        for host in body["hosts"]
        if host != MANAGER
    )


def swarm_hostvars(**addresses):
    return {
        node: {"ansible_facts": {"default_ipv4": {"address": address}}}
        for node, address in addresses.items()
    }


class TestWorkspacesInventory(unittest.TestCase):
    def test_a_host_as_ansible_passes_it_dumps_like_a_plain_one(self):
        self.assertEqual(
            compose_workspaces({"localhost": tagged(HOST)}), compose_workspaces()
        )

    def test_compose_dumps_the_one_platform_host_as_before(self):
        self.assertEqual(
            compose_workspaces(),
            dump_yaml_str(
                {
                    "all": {
                        "children": {
                            "web-app-keycloak": {"hosts": {HOST: {}}},
                            "web-app-semaphore": {"hosts": {HOST: {}}},
                        }
                    }
                }
            ),
        )

    def test_a_platform_host_in_no_group_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            platform.semaphore_fixture_workspaces(
                PLATFORM_INVENTORY, {"absent": HOST}, "absent", NODE_GROUPS, {}
            )

    def test_every_swarm_node_joins_the_node_groups_under_its_name(self):
        loaded = swarm_workspaces()
        self.assertEqual(
            loaded["all"]["children"]["svc-swarm-node"]["hosts"],
            {MANAGER: {}, **SWARM_CONNECTIONS},
        )
        self.assertNotIn("svc-storage-nfs-server", loaded["all"]["children"])

    def test_the_app_groups_of_the_lab_keep_the_stack_host_alone(self):
        loaded = swarm_workspaces()
        self.assertEqual(workers_outside_node_groups(loaded), [])
        self.assertEqual(
            loaded["all"]["children"]["web-app-semaphore"]["hosts"], {MANAGER: {}}
        )

    def test_negative_control_mirroring_every_group_puts_workers_into_app_groups(self):
        every_group = list(load_yaml_str(SWARM_INVENTORY)["all"]["children"])
        self.assertEqual(
            workers_outside_node_groups(swarm_workspaces(node_groups=every_group)),
            [
                f"svc-storage-nfs-client: {WORKER}",
                f"svc-storage-nfs-client: {WORKER_2}",
                f"web-app-semaphore: {WORKER}",
                f"web-app-semaphore: {WORKER_2}",
            ],
        )

    def test_negative_control_one_flattened_host_resolves_compose(self):
        loaded = swarm_workspaces(nodes={MANAGER: HOST})
        self.assertEqual(len(loaded["all"]["children"]["svc-swarm-node"]["hosts"]), 1)


class TestNodeConnections(unittest.TestCase):
    def test_every_node_but_the_stack_host_is_reached_at_its_address(self):
        self.assertEqual(
            platform.semaphore_fixture_node_connections(
                SWARM_NODES,
                swarm_hostvars(
                    **{
                        MANAGER: "192.168.244.10",
                        WORKER: "192.168.244.11",
                        WORKER_2: "192.168.244.12",
                    }
                ),
                MANAGER,
            ),
            SWARM_CONNECTIONS,
        )

    def test_negative_control_a_node_without_gathered_address_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            platform.semaphore_fixture_node_connections(
                SWARM_NODES, swarm_hostvars(**{MANAGER: "192.168.244.10"}), MANAGER
            )


NODE_ONION = "nodeaddress.onion"
TOR_PLATFORM_HOST_VARS = f"""
ansible_connection: local
DOMAIN_PRIMARY: infinito.example
NETWORK_MODE: multi
applications:
  svc-net-tor:
    services:
      tor:
        node: {NODE_ONION}
"""
MESH_SPECS = [{"name": "wg-swarm", "subnet": "10.77.0.0/24"}]
MESH_PLATFORM_HOST_VARS = dump_yaml_str(
    {
        "DOMAIN_PRIMARY": "infinito.example",
        "applications": {
            "svc-net-wireguard": {
                "networks": {
                    "meshes": MESH_SPECS,
                    "interfaces": [
                        {
                            "name": "wg-swarm",
                            "host": MANAGER,
                            "address": "10.77.0.1",
                            "peers": [{"host": WORKER, "address": "10.77.0.2"}],
                        }
                    ],
                }
            }
        },
    }
)
TOR_SWARM_INVENTORY = dump_yaml_str(
    {
        "all": {
            "children": {
                **load_yaml_str(SWARM_INVENTORY)["all"]["children"],
                "svc-net-tor": {"hosts": {MANAGER: LAB_CONNECTION}},
            }
        }
    }
)


def tor_fixture_files(with_node_files=True):
    """Args:
    with_node_files: whether the nodes beside the stack host get the
        ``semaphore_fixture_node_host_vars`` files.

    Returns:
        ``{path: content}`` of the Workspaces inventory of a multi-network
        swarm platform, as the fixture commits it.
    """
    host_vars = platform.semaphore_fixture_host_vars(
        TOR_PLATFORM_HOST_VARS, {}, CONNECTION, {}, []
    )
    files = {
        "workspaces.yml": platform.semaphore_fixture_workspaces(
            TOR_SWARM_INVENTORY, SWARM_NODES, MANAGER, NODE_GROUPS, SWARM_CONNECTIONS
        ),
        f"host_vars/{MANAGER}.yml": host_vars,
    }
    if with_node_files:
        files.update(
            (entry["path"], entry["content"])
            for entry in platform.semaphore_fixture_node_host_vars(
                host_vars, SWARM_CONNECTIONS.keys()
            )
        )
    return files


def onionless_tor_hosts(files):
    """Args:
    files: as ``tor_fixture_files`` returns them.

    Returns:
        Every host of the Workspaces inventory, as Ansible loads it, that Tor
        serves but that resolves no node onion address, where
        ``get_merged_domains`` refuses to build the domains OIDC reads.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for path, content in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(content)
        loader = DataLoader()
        inventory = InventoryManager(
            loader=loader, sources=[str(root / "workspaces.yml")]
        )
        manager = VariableManager(loader=loader, inventory=inventory)
        found = []
        for host in inventory.get_hosts():
            variables = manager.get_vars(host=host)
            apps = variables.get("applications") or {}
            if tor_serves_host(variables) and not node_onion_of(apps, variables):
                found.append(host.name)
        return sorted(found)


class TestNodeHostVars(unittest.TestCase):
    def test_every_node_resolves_the_platform_variables_without_its_connection(
        self,
    ):
        host_vars = platform.semaphore_fixture_host_vars(
            TOR_PLATFORM_HOST_VARS, {}, CONNECTION, {}, []
        )
        entries = platform.semaphore_fixture_node_host_vars(
            host_vars, [tagged(WORKER_2), WORKER]
        )
        self.assertEqual(
            [entry["path"] for entry in entries],
            [f"host_vars/{WORKER}.yml", f"host_vars/{WORKER_2}.yml"],
        )
        expected = {
            key: value
            for key, value in load_yaml_str(host_vars).items()
            if not key.startswith("ansible_")
        }
        for entry in entries:
            with self.subTest(path=entry["path"]):
                self.assertEqual(load_yaml_str(entry["content"]), expected)

    def test_no_node_claims_the_mesh_interface_of_the_stack_host(self):
        host_vars = platform.semaphore_fixture_host_vars(
            MESH_PLATFORM_HOST_VARS, {}, CONNECTION, {}, []
        )
        for entry in platform.semaphore_fixture_node_host_vars(host_vars, [WORKER]):
            applications = load_yaml_str(entry["content"])["applications"]
            self.assertEqual(interfaces(applications), [])
            self.assertEqual(
                applications["svc-net-wireguard"]["networks"]["meshes"], MESH_SPECS
            )

    def test_negative_control_the_stack_host_vars_carry_its_mesh_interface(self):
        host_vars = platform.semaphore_fixture_host_vars(
            MESH_PLATFORM_HOST_VARS, {}, CONNECTION, {}, []
        )
        self.assertEqual(
            [
                entry["host"]
                for entry in interfaces(load_yaml_str(host_vars)["applications"])
            ],
            [MANAGER],
        )

    def test_every_tor_served_node_resolves_the_node_onion(self):
        self.assertEqual(onionless_tor_hosts(tor_fixture_files()), [])

    def test_negative_control_workers_without_host_vars_resolve_no_onion(self):
        self.assertEqual(
            onionless_tor_hosts(tor_fixture_files(with_node_files=False)),
            [WORKER, WORKER_2],
        )


class TestNodeKnownHosts(unittest.TestCase):
    def result(self, content):
        return {
            "content": base64.b64encode(content.encode()).decode(),
            "node": {"key": WORKER, "value": WORKER_CONNECTION},
        }

    def test_the_line_pins_the_key_at_the_address_the_runner_dials(self):
        self.assertEqual(
            platform.semaphore_fixture_node_known_hosts(
                [self.result("ssh-ed25519 AAAAworker root@wrk\n")], "node"
            ),
            ["192.168.244.11 ssh-ed25519 AAAAworker"],
        )

    def test_negative_control_an_empty_key_file_is_refused(self):
        with self.assertRaises(AnsibleFilterError):
            platform.semaphore_fixture_node_known_hosts([self.result("\n")], "node")


class TestInventoryFindings(unittest.TestCase):
    def setUp(self):
        self.workspaces = compose_workspaces()

    def test_the_two_inventories_keep_their_hosts_apart(self):
        self.assertEqual(
            platform.semaphore_fixture_inventory_findings(
                devices(TARGET), self.workspaces, [HOST], TARGET
            ),
            [],
        )

    def test_the_swarm_nodes_together_pass(self):
        workspaces = dump_yaml_str(swarm_workspaces())
        self.assertEqual(
            platform.semaphore_fixture_inventory_findings(
                devices(TARGET), workspaces, SWARM_NODES.values(), TARGET
            ),
            [],
        )

    def test_negative_control_a_missing_swarm_node_fails(self):
        workspaces = dump_yaml_str(swarm_workspaces(nodes={MANAGER: MANAGER}))
        self.assertEqual(
            platform.semaphore_fixture_inventory_findings(
                devices(TARGET), workspaces, SWARM_NODES.values(), TARGET
            ),
            [
                f"workspaces.yml lists ['{MANAGER}'], not the platform nodes {sorted(SWARM_NODES)} alone"
            ],
        )

    def test_negative_control_a_platform_host_planted_in_devices_fails(self):
        self.assertEqual(
            platform.semaphore_fixture_inventory_findings(
                devices(TARGET, HOST), self.workspaces, [HOST], TARGET
            ),
            [
                f"devices.yml lists the platform host {HOST}, so every deploy would reach it"
            ],
        )

    def test_negative_control_a_target_planted_in_workspaces_fails(self):
        workspaces = dump_yaml_str(
            {
                "all": {
                    "children": {
                        "web-app-semaphore": {"hosts": {HOST: {}}},
                        "web-svc-html": {"hosts": {TARGET: {}}},
                    }
                }
            }
        )
        self.assertEqual(
            platform.semaphore_fixture_inventory_findings(
                devices(TARGET), workspaces, [HOST], TARGET
            ),
            [
                f"workspaces.yml lists ['{HOST}', '{TARGET}'], not the platform nodes ['{HOST}'] alone"
            ],
        )


FIXTURE_KEY = "ssh-ed25519 AAAAfixture fixture"
OTHER_KEYS = {
    "app-control": "ssh-ed25519 AAAAcontrol",
    "deploy": "ssh-ed25519 AAAAdeploy",
    "target": "ssh-ed25519 AAAAtarget",
}


class TestKeyFindings(unittest.TestCase):
    def test_a_distinct_fixture_key_has_no_finding(self):
        self.assertEqual(
            platform.semaphore_fixture_key_findings(FIXTURE_KEY, OTHER_KEYS), []
        )

    def test_negative_control_a_key_equal_to_app_control_deploy_or_target_is_caught(
        self,
    ):
        for name in OTHER_KEYS:
            with self.subTest(name=name):
                others = {**OTHER_KEYS, name: "ssh-ed25519 AAAAfixture other-comment"}
                self.assertEqual(
                    platform.semaphore_fixture_key_findings(FIXTURE_KEY, others),
                    [f"the fixture key equals the {name} key"],
                )


if __name__ == "__main__":
    unittest.main()
