from __future__ import annotations

import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.test.core import TestModule
from ansible.template import Templar
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

_ROLE = Path(PROJECT_ROOT) / "roles" / "web-app-mailu"
_VARS = load_yaml_any(str(_ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
_GENERAL = load_yaml_any(
    str(Path(PROJECT_ROOT) / "group_vars" / "all" / "00_general.yml"),
    default_if_missing={},
)
_CORE = load_yaml_any(str(_ROLE / "tasks" / "00_core.yml"), default_if_missing=[])
_MANAGER_OPS = load_yaml_any(
    str(_ROLE / "tasks" / "02_manager_ops.yml"), default_if_missing=[]
)
_ENV = read_text(str(_ROLE / "templates" / "env.j2"))
_MASTER = read_text(str(_ROLE / "templates" / "postfix.master.j2"))
_SUBNET = "10.192.40.0/24"
_SUBNET6 = "fd3f:6fa1:8374:28::/64"
_PINNED = [
    "smtp/unix=smtp unix - - n - - smtp -o inet_protocols=ipv4",
    "relay/unix=relay unix - - n - - smtp -o inet_protocols=ipv4",
]


def _render(template: str, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _role_subnets(subnet6: str):
    def lookup(name, *terms, **kwargs):
        if name != "role_subnets" or terms != ("web-app-mailu",) or kwargs:
            raise AssertionError(f"unexpected lookup {name}{terms}")
        return [_SUBNET, subnet6] if subnet6 else [_SUBNET]

    return lookup


def _subnet6(subnet6: str) -> str:
    env = NativeEnvironment(undefined=StrictUndefined)
    env.tests.update(TestModule().tests())
    env.globals["lookup"] = _role_subnets(subnet6)
    rendered = env.from_string(_VARS["MAILU_SUBNET6"]).render(
        application_id="web-app-mailu"
    )
    return rendered or ""


def _master_lines(*, ipv6_active: bool, outbound_ipv6: bool) -> list[str]:
    pin = _render(
        _GENERAL["MAIL_OUTBOUND_IPV4_PIN"],
        NETWORK_IPV6_ACTIVE=ipv6_active,
        MAIL_OUTBOUND_IPV6=outbound_ipv6,
    )
    return (_render(_MASTER, MAIL_OUTBOUND_IPV4_PIN=pin) or "").splitlines()


def _subnet_lines(subnet6: str) -> list[str]:
    start = _ENV.index("SUBNET=")
    block = _ENV[start : _ENV.index("DOMAIN=", start)]
    return _render(block, MAILU_SUBNET=_SUBNET, MAILU_SUBNET6=subnet6).splitlines()


def _task(tasks: list[dict], name: str) -> dict:
    return next(task for task in tasks if task.get("name") == name)


class TestOutboundIpv4Pin(unittest.TestCase):
    def test_standard_pins_both_smtp_clients_to_ipv4(self):
        self.assertEqual(_master_lines(ipv6_active=True, outbound_ipv6=False), _PINNED)

    def test_legacy_renders_an_empty_override(self):
        self.assertEqual(_master_lines(ipv6_active=False, outbound_ipv6=False), [])

    def test_the_flag_is_refused(self):
        that = _task(
            _CORE, "✅ Refuse the outbound IPv6 flag, which no Mailu facts check backs"
        )["ansible.builtin.assert"]["that"]
        self.assertEqual(that, ["not (MAIL_OUTBOUND_IPV6 | bool)"])

    def test_the_override_lands_where_postfix_reads_it(self):
        task = _task(_CORE, "📄 Render the Postfix master.cf overrides")
        self.assertEqual(task["template"]["dest"], "{{ MAILU_POSTFIX_MASTER_FILE }}")
        self.assertEqual(
            _render(
                _VARS["MAILU_POSTFIX_MASTER_FILE"],
                MAILU_OVERRIDES_DIR="/var/lib/mailu/overrides",
            ),
            "/var/lib/mailu/overrides/postfix.master",
        )

    def test_a_changed_override_restarts_smtp(self):
        block = _task(
            _MANAGER_OPS,
            "🔄 Restart Mailu smtp so the Postfix master.cf overrides apply",
        )
        self.assertEqual(block["when"], "mailu_postfix_master is changed")
        self.assertEqual(
            [task["when"] for task in block["block"]],
            ["IS_COMPOSE_MODE", "IS_SWARM_MODE"],
        )


class TestSubnet6(unittest.TestCase):
    def test_an_ipv4_network_sets_no_subnet6(self):
        self.assertEqual(_subnet6(""), "")
        self.assertEqual(_subnet_lines(""), [f"SUBNET={_SUBNET}"])

    def test_a_dual_stack_network_sets_only_its_own_64(self):
        self.assertEqual(_subnet6(_SUBNET6), _SUBNET6)
        self.assertEqual(
            _subnet_lines(_SUBNET6), [f"SUBNET={_SUBNET}", f"SUBNET6={_SUBNET6}"]
        )

    def test_relaynets_stays_empty(self):
        self.assertIn("\nRELAYNETS=\n", _ENV)


if __name__ == "__main__":
    unittest.main()
