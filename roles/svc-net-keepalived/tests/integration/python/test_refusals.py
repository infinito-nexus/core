# covers: roles/svc-net-keepalived/** tasks/utils/once/flag.yml
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

_REFUSED = re.compile(
    r"^\[ERROR\]: Task failed: Action failed: "
    r"(?P<host>\S+) carries svc-net-keepalived (?P<swarm>in a swarm)?",
    re.MULTILINE,
)
_RECAP = re.compile(
    r"^(?P<host>\S+)\s*:\s*ok=\d+\s+changed=(?P<changed>\d+)\s+"
    r"unreachable=\d+\s+failed=(?P<failed>\d+)",
    re.MULTILINE,
)
NOWHERE = "/dev/null/keepalived.conf"
SHARED = "192.0.2.100"
_LOCAL = {
    "ansible_connection": "local",
    "ansible_python_interpreter": sys.executable,
}
OWN = {"interface": "eth0", "address": "192.0.2.1"}
PEER = {"host": "server-2", "interface": "eth0", "address": "192.0.2.2"}
FAULTS = {
    "unset": ({"address": "", "router_id": "", "members": []}, {}),
    "no-address": ({"address": ""}, {}),
    "half-an-address": ({"address": "192.0"}, {}),
    "no-router-id": ({"router_id": ""}, {}),
    "router-id-too-high": ({"router_id": 256}, {}),
    "stranger": ({"members": [{"host": "somebody-else", **OWN}]}, {}),
    "named-twice": ({"members": [{"host": "named-twice", **OWN}] * 2}, {}),
    "no-interface": (
        {"members": [{"host": "no-interface", "address": "192.0.2.1"}]},
        {},
    ),
    "peer-without-address": (
        {
            "members": [
                {"host": "peer-without-address", **OWN},
                {"host": "server-2", "interface": "eth0"},
            ]
        },
        {},
    ),
    "dns-names-another-address": (
        {"members": [{"host": "dns-names-another-address", **OWN}, PEER]},
        {"networks": {"internet": {"ip4": "192.0.2.1"}}},
    ),
    "peer-without-name": (
        {
            "members": [
                {"host": "peer-without-name", **OWN},
                {"interface": "eth0", "address": "192.0.2.2"},
            ]
        },
        {},
    ),
    "peer-with-the-own-address": (
        {
            "members": [
                {"host": "peer-with-the-own-address", **OWN},
                {**PEER, "address": OWN["address"]},
            ]
        },
        {},
    ),
    "shares-a-member-address": (
        {
            "address": "192.0.2.2",
            "members": [{"host": "shares-a-member-address", **OWN}, PEER],
        },
        {"networks": {"internet": {"ip4": "192.0.2.2"}}},
    ),
    "not-its-address": ({}, {"addresses": ["192.0.2.3"]}),
    "members-left-blank": ({"members": None}, {}),
    "members-as-names": ({"members": ["members-as-names"]}, {}),
    "proxies-left-blank": ({"trusted_proxies": None}, {}),
    "trusts-everybody": ({"trusted_proxies": ["0.0.0.0/0"]}, {}),
    "trusts-half-the-internet": ({"trusted_proxies": ["128.0.0.0/1"]}, {}),
    "trusts-a-link-local-zone": ({"trusted_proxies": ["fe80::1%eth0"]}, {}),
    "trusts-a-netmask": ({"trusted_proxies": ["198.51.100.0/255.255.255.0"]}, {}),
    "trusts-loopback": ({"trusted_proxies": ["127.0.0.1"]}, {}),
    "trusts-mapped-loopback": ({"trusted_proxies": ["::ffff:127.0.0.1"]}, {}),
    "42": ({"members": [{"host": 42, **OWN}]}, {}),
    "trusts-an-impossible-network": ({"trusted_proxies": ["198.51.100.0/33"]}, {}),
    "trusts-a-name": ({"trusted_proxies": ["cdn.invalid"]}, {}),
    "unknown-interface": ({}, {"interfaces": ["eth1"]}),
    "swarm": ({}, {"IS_COMPOSE_MODE": False}),
}
TRUSTED = ["198.51.100.0/24", "203.0.113.7", "2001:DB8::/32"]


def _host(name: str, shared: dict, variables: dict) -> dict:
    """
    Args:
        name: the inventory name of the host.
        shared: what differs from usable settings in ``networks.shared``.
        variables: what differs from the variables all hosts have.
    """
    usable = {
        "address": SHARED,
        "router_id": 51,
        "members": [{"host": name, **OWN}],
        "trusted_proxies": [],
    }
    return {"shared": {**usable, **shared}, **variables}


def _write_play(work: Path, hosts: dict[str, dict], role_vars: dict) -> list[str]:
    (work / "tasks").symlink_to(PROJECT_ROOT / "tasks")
    inventory, playbook = work / "inventory.yml", work / "playbook.yml"
    dump_yaml(
        inventory,
        {
            "all": {
                "vars": {
                    **_LOCAL,
                    "IS_COMPOSE_MODE": True,
                    "networks": {"internet": {"ip4": SHARED}},
                    "interfaces": ["lo", "eth0"],
                    "addresses": [OWN["address"]],
                },
                "children": {"svc-net-keepalived": {"hosts": hosts}},
            }
        },
    )
    know_the_host = {
        "ansible.builtin.set_fact": {
            "interfaces": "{{ interfaces }}",
            "all_ipv4_addresses": "{{ addresses }}",
            "cacheable": True,
        }
    }
    load_role = {
        "ansible.builtin.include_role": {"name": "svc-net-keepalived"},
        "vars": {
            "KEEPALIVED_SHARED": "{{ shared }}",
            "KEEPALIVED_CONF": NOWHERE,
            "KEEPALIVED_DROPIN": NOWHERE,
            **role_vars,
        },
    }
    dump_yaml(
        playbook,
        [{"hosts": "all", "gather_facts": False, "tasks": [know_the_host, load_role]}],
    )
    return ["ansible-playbook", "-i", str(inventory), str(playbook)]


def _output(hosts: dict[str, dict], role_vars: dict) -> str:
    """
    Args:
        hosts: the hosts of the group ``svc-net-keepalived`` with their variables.
        role_vars: the role's variables that do not come from its own files.
    """
    with tempfile.TemporaryDirectory(prefix="keepalived-refusals-") as work:
        result = subprocess.run(
            _write_play(Path(work), hosts, role_vars),
            cwd=PROJECT_ROOT,
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": f"{work}/local",
                "ANSIBLE_REMOTE_TEMP": f"{work}/remote",
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
    return result.stdout + result.stderr


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestRefusals(unittest.TestCase):
    def test_only_unusable_settings_are_refused(self) -> None:
        hosts = {
            name: _host(name, shared, variables)
            for name, (shared, variables) in FAULTS.items()
        }
        hosts["usable"] = _host("usable", {"trusted_proxies": TRUSTED}, {})
        output = _output(hosts, {"KEEPALIVED_CARRIERS": ["{{ inventory_hostname }}"]})

        self.assertEqual(
            {m["host"]: (m["changed"], m["failed"]) for m in _RECAP.finditer(output)},
            dict.fromkeys(hosts, ("0", "1")),
            output,
        )
        self.assertEqual(
            {m["host"]: m["swarm"] is not None for m in _REFUSED.finditer(output)},
            {host: host == "swarm" for host in FAULTS},
        )

    def test_two_hosts_in_the_group_are_refused(self) -> None:
        hosts = {name: _host(name, {}, {}) for name in ("server-1", "server-2")}

        refused = _REFUSED.finditer(_output(hosts, {}))

        self.assertEqual({m["host"] for m in refused}, set(hosts))


if __name__ == "__main__":
    unittest.main()
