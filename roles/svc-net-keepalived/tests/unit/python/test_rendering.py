# covers: roles/svc-net-keepalived/** roles/sys-sysctl/vars/main.yml
from __future__ import annotations

import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-net-keepalived"
SYSCTL_ROLE = PROJECT_ROOT / "roles" / "sys-sysctl"
HEALTH = (
    "KEEPALIVED_HEALTH_NAME",
    "KEEPALIVED_HEALTH_PROGRAM",
    "KEEPALIVED_HEALTH_URL",
)
DERIVED = (
    "KEEPALIVED_MEMBER_HOSTS",
    "KEEPALIVED_MEMBER",
    "KEEPALIVED_PEERS",
    "KEEPALIVED_PRIORITY",
)


def _shared(count: int) -> dict:
    return {
        "address": "192.0.2.100",
        "router_id": 51,
        "members": [
            {
                "host": f"server-{number}",
                "interface": f"eth{number}",
                "address": f"192.0.2.{number}",
            }
            for number in range(1, count + 1)
        ],
    }


def _render(shared: dict, host: str) -> str:
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    values = {
        "KEEPALIVED_SHARED": shared,
        **{name: declared[name] for name in HEALTH},
        "inventory_hostname": host,
    }
    native = NativeEnvironment(undefined=StrictUndefined)
    for name in DERIVED:
        values[name] = native.from_string(declared[name]).render(values)
    environment = Environment(
        loader=FileSystemLoader(ROLE / "templates"),
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    return environment.get_template("keepalived.conf.j2").render(values)


def _parse(text: str) -> dict:
    """
    Args:
        text: a configuration of nested ``name {`` blocks, one item per line.

    Returns:
        Blocks as mappings by their full name; an item maps to its arguments.
    """
    root: dict = {}
    stack = [root]
    for raw in text.splitlines():
        line = raw.strip().rstrip(";")
        if not line:
            continue
        if line == "}":
            stack.pop()
        elif line.endswith("{"):
            stack.append(stack[-1].setdefault(line[:-1].strip(), {}))
        else:
            name, _, arguments = line.partition(" ")
            stack[-1].setdefault(name, []).append(arguments)
    if len(stack) != 1:
        raise AssertionError(f"unbalanced braces in:\n{text}")
    return root


def _instances(count: int) -> dict[str, dict]:
    shared = _shared(count)
    return {
        member["host"]: _parse(_render(shared, member["host"]))["vrrp_instance shared"]
        for member in shared["members"]
    }


class TestServers(unittest.TestCase):
    def test_every_server_talks_to_every_other_and_never_to_itself(self) -> None:
        for count in (2, 3):
            instances = _instances(count)
            own = {
                host: instance["unicast_src_ip"][0]
                for host, instance in instances.items()
            }
            for host, instance in instances.items():
                with self.subTest(servers=count, host=host):
                    self.assertEqual(
                        set(instance["unicast_peer"]),
                        set(own.values()) - {own[host]},
                    )

    def test_a_single_server_renders_no_peer_block(self) -> None:
        (instance,) = _instances(1).values()

        self.assertNotIn("unicast_peer", instance)
        self.assertNotIn("unicast_src_ip", instance)

    def test_the_first_server_in_the_list_wins_an_open_election(self) -> None:
        for count in (2, 3):
            with self.subTest(servers=count):
                priorities = [
                    int(instance["priority"][0])
                    for instance in _instances(count).values()
                ]
                self.assertEqual(priorities, sorted(set(priorities), reverse=True))
                self.assertTrue(all(1 <= value <= 254 for value in priorities))

    def test_every_server_claims_the_same_address_on_its_own_interface(self) -> None:
        for count in (1, 2, 3):
            shared = _shared(count)
            claims = {
                host: (
                    *instance["virtual_ipaddress"],
                    *instance["virtual_router_id"],
                    *instance["interface"],
                )
                for host, instance in _instances(count).items()
            }
            with self.subTest(servers=count):
                self.assertEqual(
                    claims,
                    {
                        member["host"]: (
                            f"{shared['address']}/32",
                            str(shared["router_id"]),
                            member["interface"],
                        )
                        for member in shared["members"]
                    },
                )


class TestRemovedFiles(unittest.TestCase):
    def test_the_removed_kernel_setting_is_the_file_sys_sysctl_writes(self) -> None:
        own = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        writer = load_yaml_any(str(SYSCTL_ROLE / ROLE_FILE_VARS_MAIN))
        environment = NativeEnvironment(undefined=StrictUndefined)
        environment.filters["entity_name"] = entity_name
        owner = environment.from_string(own["KEEPALIVED_SYSCTL_OWNER"]).render(own)

        self.assertEqual(
            environment.from_string(own["KEEPALIVED_SYSCTL_FILE"]).render(
                KEEPALIVED_SYSCTL_OWNER=owner
            ),
            environment.from_string(writer["sys_sysctl_file"]).render(
                sys_sysctl_owner=owner
            ),
        )


if __name__ == "__main__":
    unittest.main()
