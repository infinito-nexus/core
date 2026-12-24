from __future__ import annotations

import json
import re
import unittest
import unittest.mock as mock

import jinja2
from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.container_ports import LookupModule
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION_ID = "svc-dns-knot"
ROLE_DIR = PROJECT_ROOT / "roles" / APPLICATION_ID
COMPOSE = read_text(str(ROLE_DIR / ROLE_FILE_TEMPL_COMPOSE))
VARS = load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))
SERVICES = load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_META_SERVICES)))
ADDRESS = "203.0.113.10"
ADDRESS_V6 = "2a01:4f8::10"
TOR_HOST = [APPLICATION_ID, "svc-net-tor"]
PLAIN_HOST = [APPLICATION_ID]
_TERM = re.compile(r"lookup\('container_ports',\s*(\{.*?\})\)", re.DOTALL)
_JINJA = jinja2.Environment(
    undefined=jinja2.StrictUndefined,
    autoescape=jinja2.select_autoescape(default_for_string=False),
)
_NATIVE = NativeEnvironment(undefined=jinja2.StrictUndefined)
_NATIVE.filters.update(
    {name: CoreFilters().filters()[name] for name in ("bool", "ternary")}
)


def bound_addresses(
    template: str, group_names: list[str], dual_stack: bool = False
) -> list[str | None]:
    """Args:
        template: the text of the knot ``compose.yml.j2``.
        group_names: the groups of the host the template renders for.
        dual_stack: whether the role network is dual-stack.

    Returns:
        The ``host_ip`` of every published DNS port, None where the port binds
        every address of the host.
    """
    bind_hosts = _NATIVE.from_string(VARS["KNOT_BIND_HOSTS"]).render(
        networks={"internet": {"ip4": ADDRESS, "ip6": ADDRESS_V6}},
        group_names=group_names,
        KNOT_DUAL_STACK=dual_stack,
    )
    (term,) = _TERM.findall(template)
    rendered = _JINJA.from_string("{{ " + term + " | tojson }}").render(
        KNOT_BIND_HOSTS=bind_hosts
    )
    lookup = LookupModule()
    lookup._loader = mock.MagicMock()
    applications = {APPLICATION_ID: {"services": SERVICES}}
    with mock.patch("plugins.lookup.container_ports.lookup_loader") as loader_mock:
        loader_mock.get.return_value = mock.MagicMock(
            run=lambda *_a, **_k: [applications]
        )
        block = lookup.run(
            [json.loads(rendered)], variables={"application_id": APPLICATION_ID}
        )[0]
    return [port.get("host_ip") for port in load_yaml_str(block)["ports"]]


class TestKnotPublishAddress(unittest.TestCase):
    def test_beside_tor_dns_binds_only_the_internet_address(self):
        self.assertEqual(bound_addresses(COMPOSE, TOR_HOST), [ADDRESS, ADDRESS])

    def test_without_tor_dns_binds_only_the_internet_address(self):
        self.assertEqual(bound_addresses(COMPOSE, PLAIN_HOST), [ADDRESS, ADDRESS])

    def test_a_dual_stack_network_binds_the_internet_address_of_both_families(self):
        for groups in (TOR_HOST, PLAIN_HOST):
            with self.subTest(groups=groups):
                self.assertEqual(
                    bound_addresses(COMPOSE, groups, dual_stack=True),
                    [ADDRESS, ADDRESS, ADDRESS_V6, ADDRESS_V6],
                )

    def test_negative_control_no_host_renders_the_wildcard_bind(self):
        for groups in (TOR_HOST, PLAIN_HOST):
            for dual_stack in (False, True):
                with self.subTest(groups=groups, dual_stack=dual_stack):
                    self.assertNotIn(None, bound_addresses(COMPOSE, groups, dual_stack))

    def test_negative_control_a_term_without_the_ip_binds_every_address(self):
        planted = COMPOSE.replace(", 'ip': KNOT_BIND_HOSTS", "")
        self.assertNotEqual(planted, COMPOSE)
        self.assertEqual(bound_addresses(planted, TOR_HOST), [None, None])


if __name__ == "__main__":
    unittest.main()
