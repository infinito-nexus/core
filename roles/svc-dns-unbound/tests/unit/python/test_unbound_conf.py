import unittest
from pathlib import Path
from types import SimpleNamespace

from ansible.plugins.filter.core import FilterModule
from ansible.plugins.test.core import TestModule
from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.bind_any import BIND_ANY_DUAL_STACK, BIND_ANY_IPV4
from tests.utils.templating import as_lookup
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_ROLE = Path(PROJECT_ROOT) / "roles" / "svc-dns-unbound"
_APPLICATION = "svc-dns-unbound"
_SUBNET = "10.192.208.0/24"
_SUBNET6 = "fd3f:6fa1:8374:d0::/64"
_INTERNAL = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
_DERIVED = (
    "UNBOUND_INTERFACES",
    "UNBOUND_SUBNETS6",
    "UNBOUND_IPV6",
    "UNBOUND_ACCESS_CIDRS",
)


def _query(subnet6: str):
    def query(name, *terms, **kwargs):
        if name == "bind_any":
            assert terms == (_APPLICATION,) and kwargs == {"families": True}
            return [BIND_ANY_IPV4, BIND_ANY_DUAL_STACK] if subnet6 else [BIND_ANY_IPV4]
        if name == "role_subnets":
            assert terms == (_APPLICATION,) and not kwargs
            return [[_SUBNET, subnet6] if subnet6 else [_SUBNET]]
        if name == "volume":
            return [SimpleNamespace(target="/var/lib/unbound")]
        raise AssertionError(f"unexpected lookup {name}")

    return query


def _environment(cls, subnet6: str):
    env = cls(
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    query = _query(subnet6)
    env.globals["query"] = query
    env.globals["lookup"] = lambda *terms, **kwargs: as_lookup(query(*terms, **kwargs))
    return env


def _server_lines(subnet6: str) -> list[str]:
    declared = load_yaml_any(str(_ROLE / ROLE_FILE_VARS_MAIN))
    native = _environment(NativeEnvironment, subnet6)
    context = {"application_id": _APPLICATION, "NETWORK_INTERNAL_CIDRS": _INTERNAL}
    for name in _DERIVED:
        context[name] = native.from_string(declared[name]).render(context)
    context.update(UNBOUND_ONION_FORWARD_ADDR="", UNBOUND_FORWARD_DNS=False)
    rendered = (
        _environment(Environment, subnet6)
        .from_string(read_text(str(_ROLE / "templates" / "unbound.conf.j2")))
        .render(context)
    )
    server = rendered.split("\n\n", 1)[0].splitlines()
    return [
        line.strip()
        for line in server
        if line.strip().startswith(("interface:", "do-ip", "access-control:"))
    ]


class TestUnboundConf(unittest.TestCase):
    def test_an_ipv4_network_renders_the_lines_of_main(self):
        self.assertEqual(
            _server_lines(""),
            [
                f"interface: {BIND_ANY_IPV4}",
                "do-ip4: yes",
                "do-ip6: no",
                *(f"access-control: {cidr} allow" for cidr in _INTERNAL),
            ],
        )

    def test_a_dual_stack_network_listens_and_allows_its_own_64(self):
        self.assertEqual(
            _server_lines(_SUBNET6),
            [
                f"interface: {BIND_ANY_IPV4}",
                f"interface: {BIND_ANY_DUAL_STACK}",
                "do-ip4: yes",
                "do-ip6: yes",
                *(f"access-control: {cidr} allow" for cidr in _INTERNAL),
                f"access-control: {_SUBNET6} allow",
            ],
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
