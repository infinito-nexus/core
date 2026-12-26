# covers: roles/web-app-stalwart/tasks/mx_strategy.yml roles/web-app-stalwart/tasks/manager_ops.yml roles/web-app-stalwart/tasks/utils/stack/guard.yml roles/web-app-stalwart/tasks/13_production_facts.yml roles/web-app-stalwart/vars/main.yml group_vars/all/00_general.yml
from __future__ import annotations

import json
import shlex
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
TASKS = load_yaml_any(str(ROLE / "tasks" / "mx_strategy.yml"), default_if_missing=[])
MANAGER_OPS = load_yaml_any(
    str(ROLE / "tasks" / "manager_ops.yml"), default_if_missing=[]
)
GUARD = load_yaml_any(
    str(ROLE / "tasks" / "utils" / "stack" / "guard.yml"), default_if_missing=[]
)
FACTS = load_yaml_any(
    str(ROLE / "tasks" / "13_production_facts.yml"), default_if_missing=[]
)
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
GENERAL = load_yaml_any(
    str(PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"),
    default_if_missing={},
)

MX = {
    "id": "a",
    "@type": "Mx",
    "name": "mx",
    "ipLookupStrategy": "v4ThenV6",
    "maxMultihomed": 2,
    "maxMxHosts": 2,
}
LOCAL = {"id": "b", "@type": "Local", "name": "local"}
ONION = {"id": "c", "@type": "Relay", "name": "onion", "host": "tor-smtp", "port": 25}


def _render(template: str, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _strategy(*, ipv6_active: bool, outbound_ipv6: bool) -> str:
    pin = _render(
        GENERAL["MAIL_OUTBOUND_IPV4_PIN"],
        NETWORK_IPV6_ACTIVE=ipv6_active,
        MAIL_OUTBOUND_IPV6=outbound_ipv6,
    )
    return _render(VARS["STALWART_MX_IP_STRATEGY"], MAIL_OUTBOUND_IPV4_PIN=pin)


def _selected(routes: list[dict], strategy: str) -> list[str]:
    facts = next(
        task["ansible.builtin.set_fact"]
        for task in TASKS
        if "ansible.builtin.set_fact" in task
    )
    return _render(
        facts["stalwart_mx_route_ids"],
        STALWART_MX_IP_STRATEGY=strategy,
        stalwart_jmap={"methodResponses": [["x:MtaRoute/get", {"list": routes}, "c0"]]},
    )


def _block() -> list[dict]:
    return next(task["block"] for task in TASKS if "block" in task)


def _flag_assertion() -> list[str]:
    return next(
        task["ansible.builtin.assert"]["that"]
        for task in GUARD
        if "MAIL_OUTBOUND_IPV6" in str(task.get("ansible.builtin.assert", ""))
    )


def _facts_argv(flag: bool) -> list[str]:
    return shlex.split(
        _render(
            FACTS[0]["ansible.builtin.script"]["cmd"],
            role_path="/role",
            STALWART_PRODUCTION_HOST="mail.example.org",
            STALWART_DOMAIN="example.org",
            STALWART_DMARC_RUA="administrator@example.org",
            STALWART_PRODUCTION_RESOLVER="",
            STALWART_PROMETHEUS_ENABLED=False,
            STALWART_MAIL_FACTS_METRICS_FILE="/metrics/mail.prom",
            MAIL_OUTBOUND_IPV6=flag,
        )
    )


class TestMxStrategy(unittest.TestCase):
    def test_standard_pins_the_mx_route_to_ipv4_until_the_flag_is_set(self):
        self.assertEqual(_strategy(ipv6_active=True, outbound_ipv6=False), "v4Only")
        self.assertEqual(_strategy(ipv6_active=True, outbound_ipv6=True), "v4ThenV6")

    def test_legacy_keeps_the_default_strategy_of_stalwart(self):
        for outbound_ipv6 in (False, True):
            with self.subTest(outbound_ipv6=outbound_ipv6):
                self.assertEqual(
                    _strategy(ipv6_active=False, outbound_ipv6=outbound_ipv6),
                    "v4ThenV6",
                )

    def test_only_mx_routes_with_another_strategy_are_selected(self):
        self.assertEqual(_selected([MX, LOCAL, ONION], "v4Only"), ["a"])
        self.assertEqual(_selected([MX, LOCAL, ONION], "v4ThenV6"), [])

    def test_the_update_sets_the_ip_strategy_of_the_selected_routes(self):
        body = json.loads(
            _render(
                _block()[0]["vars"]["stalwart_jmap_body"],
                stalwart_mx_route_ids=["a"],
                STALWART_MX_IP_STRATEGY="v4Only",
            )
        )
        self.assertEqual(
            body["methodCalls"],
            [
                [
                    "x:MtaRoute/set",
                    {"update": {"a": {"ipLookupStrategy": "v4Only"}}},
                    "c0",
                ]
            ],
        )

    def test_the_settings_reload_after_the_update(self):
        self.assertEqual(
            _block()[-1]["vars"]["stalwart_jmap_body"],
            "{{ STALWART_JMAP_RELOAD_SETTINGS }}",
        )

    def test_the_manager_runs_the_strategy_tasks(self):
        self.assertIn(
            "mx_strategy.yml", [task.get("include_tasks") for task in MANAGER_OPS]
        )

    def test_the_flag_requires_a_production_mail_host(self):
        def holds(flag: bool, host: str) -> bool:
            return all(
                _render(
                    "{{ " + condition + " }}",
                    MAIL_OUTBOUND_IPV6=flag,
                    STALWART_PRODUCTION_HOST=host,
                )
                is True
                for condition in _flag_assertion()
            )

        self.assertTrue(holds(False, ""))
        self.assertTrue(holds(True, "mail.example.org"))
        self.assertFalse(holds(True, ""))

    def test_the_facts_check_requires_the_ipv6_ptr_only_with_the_flag(self):
        self.assertNotIn("--require-ipv6-ptr", _facts_argv(False))
        self.assertIn("--require-ipv6-ptr", _facts_argv(True))


if __name__ == "__main__":
    unittest.main()
