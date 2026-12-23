# covers: group_vars/all/08_networks.yml roles/sys-dns-wildcards/filter_plugins/wildcard_dns.py roles/sys-dns-wildcards/vars/main.yml roles/sys-svc-dns/tasks/01_apex.yml roles/web-app-bluesky/tasks/05_dns.yml
import importlib.util
import unittest
from pathlib import Path
from typing import ClassVar

from ansible.plugins.filter.core import combine, ternary, to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.domain_tools import to_zone
from plugins.filter.ip_global import is_global_ip
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_NETWORK_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"
_APEX_TASKS = Path(PROJECT_ROOT) / "roles" / "sys-svc-dns" / "tasks" / "01_apex.yml"
_WILDCARD_ROLE = Path(PROJECT_ROOT) / "roles" / "sys-dns-wildcards"
_WILDCARD_VARS = _WILDCARD_ROLE / ROLE_FILE_VARS_MAIN
_WILDCARD_PLUGIN = _WILDCARD_ROLE / "filter_plugins" / "wildcard_dns.py"
_BLUESKY_DNS = Path(PROJECT_ROOT) / "roles" / "web-app-bluesky" / "tasks" / "05_dns.yml"
GLOBAL = "2a01:4f8::1"


class TestAaaaEnabled(unittest.TestCase):
    env: ClassVar[Environment]
    source: ClassVar[str]

    @classmethod
    def setUpClass(cls):
        cls.env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        cls.env.filters["bool"] = to_bool
        cls.env.filters["is_global_ip"] = is_global_ip
        cls.source = load_yaml(_NETWORK_VARS)["NETWORK_AAAA_ENABLED"]

    def _render(self, ip6: str) -> str:
        return self.env.from_string(self.source).render(
            networks={"internet": {"ip4": "203.0.113.10", "ip6": ip6}},
        )

    def test_a_global_address_publishes(self):
        self.assertEqual(
            "True",
            self._render(GLOBAL),
            "hosts publishing AAAA on main must keep publishing it until the flavor switch exists",
        )

    def test_no_address_that_is_not_global_publishes(self):
        for ip6 in (
            "",
            "::1",
            "fd00::1",
            "fe80::1",
            "2001:db8::1",
            "::ffff:91.198.174.192",
            "ff0e::1",
        ):
            with self.subTest(ip6=ip6):
                self.assertEqual("False", self._render(ip6))

    def _apex_aaaa_tasks(self) -> dict[str, dict]:
        return {
            task["community.general.cloudflare_dns"].get("state"): task
            for task in load_yaml_any(str(_APEX_TASKS))
            if task["community.general.cloudflare_dns"]["type"] == "AAAA"
        }

    def test_the_apex_aaaa_is_written_only_while_published(self):
        tasks = self._apex_aaaa_tasks()
        self.assertEqual(set(tasks), {"present", "absent"})
        self.assertEqual(tasks["present"]["when"], ["NETWORK_AAAA_PUBLISHED | bool"])

    def test_the_apex_aaaa_is_removed_while_not_published(self):
        task = self._apex_aaaa_tasks()["absent"]
        self.assertEqual(task["when"], ["not (NETWORK_AAAA_PUBLISHED | bool)"])
        self.assertNotIn("content", task["community.general.cloudflare_dns"])

    def _wildcard_aaaa_records(self, published: bool) -> list[dict]:
        spec = importlib.util.spec_from_file_location("wildcard_dns", _WILDCARD_PLUGIN)
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters.update(bool=to_bool, **plugin.FilterModule().filters())
        source = load_yaml(_WILDCARD_VARS)["SYN_DNS_WILDCARD_RECORDS"]
        records = env.from_string(source).render(
            CURRENT_PLAY_DOMAINS_ALL=["cloud.example.org", "a.apps.example.org"],
            NETWORK_AAAA_PUBLISHED=published,
            SYN_DNS_WILDCARD_APEXES=["example.org"],
            networks={"internet": {"ip4": "203.0.113.10", "ip6": GLOBAL}},
            parent_dns_proxied=False,
        )
        return [record for record in records if record["type"] == "AAAA"]

    def test_the_wildcards_publish_their_aaaa_records_only_through_the_gate(self):
        records = self._wildcard_aaaa_records(True)
        self.assertEqual({record["name"] for record in records}, {"*", "*.apps"})
        for record in records:
            with self.subTest(name=record["name"]):
                self.assertEqual(record["content"], GLOBAL)

    def test_the_wildcards_withdraw_their_aaaa_records_while_not_published(self):
        records = self._wildcard_aaaa_records(False)
        self.assertEqual({record["name"] for record in records}, {"*", "*.apps"})
        for record in records:
            with self.subTest(name=record["name"]):
                self.assertEqual(record["state"], "absent")
                self.assertNotIn("content", record)

    def _bluesky_aaaa_records(self, published: bool) -> list[dict]:
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters.update(
            bool=to_bool, combine=combine, ternary=ternary, to_zone=to_zone
        )
        source = load_yaml_any(str(_BLUESKY_DNS))[0]["vars"]["cloudflare_records"]
        records = env.from_string(source).render(
            BLUESKY_API_DOMAIN="api.bluesky.example.org",
            BLUESKY_WEB_DOMAIN="bluesky.example.org",
            BLUESKY_WEB_ENABLED=True,
            BLUESKY_VIEW_DOMAIN_FINAL="view.bluesky.example.org",
            BLUESKY_VIEW_ENABLED=True,
            DOMAIN_PRIMARY="example.org",
            NETWORK_AAAA_PUBLISHED=published,
            networks={"internet": {"ip4": "203.0.113.10", "ip6": GLOBAL}},
        )
        return [record for record in records if record["type"] == "AAAA"]

    def test_bluesky_publishes_its_aaaa_records_only_through_the_gate(self):
        records = self._bluesky_aaaa_records(True)
        self.assertEqual(len(records), 3)
        for record in records:
            with self.subTest(name=record["name"]):
                self.assertEqual(record["state"], "present")
                self.assertEqual(record["content"], GLOBAL)

    def test_bluesky_withdraws_every_aaaa_of_its_names_while_not_published(self):
        records = self._bluesky_aaaa_records(False)
        self.assertEqual(len(records), 3)
        for record in records:
            with self.subTest(name=record["name"]):
                self.assertEqual(record["state"], "absent")
                self.assertNotIn("content", record)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
