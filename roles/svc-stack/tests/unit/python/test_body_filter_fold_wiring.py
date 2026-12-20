# covers: roles/svc-stack/** roles/svc-stack/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-prx-openresty/handlers/main.yml
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.template import Templar, trust_as_template
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.network_of import FilterModule as NetworkFilters
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_HANDLERS_MAIN, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
STACK = ROLES / "svc-stack"
VHOST = STACK / "tasks" / "proxy" / "vhost.yml"
ONION = "a" * 56 + ".onion"


def _tasks(path):
    return load_yaml_any(str(path)) or []


def _named(tasks, prefix):
    return next(t for t in tasks if str(t.get("name", "")).startswith(prefix))


class TestTheVhostWriteCarriesTheLua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = _tasks(VHOST)

    def test_the_probe_queue_tags_each_vhost_with_its_phase(self):
        queue = _named(self.tasks, "🧊 Queue the probe")
        expression = queue["ansible.builtin.set_fact"]["front_proxy_deferred_probes"]
        queued = {"a.example.org": {"url": "https://a.example.org/"}}
        probe = {"url": "https://x.example.org/"}
        env = NativeEnvironment(undefined=StrictUndefined)
        env.filters.update(CoreFilters().filters())
        env.filters.update(NetworkFilters().filters())
        tagged = {**queued, "x.example.org": {**probe, "phase": "entered"}}
        for domain, expected in (("x.example.org", tagged), (ONION, queued)):
            with self.subTest(domain=domain):
                self.assertEqual(
                    env.from_string(expression).render(
                        front_proxy_deferred_probes=queued,
                        front_proxy_domain=domain,
                        front_proxy_probe=probe,
                        stack_front_phase="entered",
                    ),
                    expected,
                )


class TestALuaOnlyChangeSkipsTheVhostRecheck(unittest.TestCase):
    def _vhost_changed(self, changed, paths):
        expression = load_yaml_any(str(STACK / ROLE_FILE_VARS_MAIN))[
            "front_proxy_vhost_changed"
        ]
        variables = {
            "nginx_conf": {"changed": changed, "changed_paths": paths},
            "front_proxy_domain_conf_dst_resolved": "/etc/nginx/conf.d/x.conf",
        }
        return Templar(loader=DataLoader(), variables=variables).template(
            trust_as_template(expression)
        )

    def test_only_a_vhost_change_triggers_the_recheck(self):
        lua = "/etc/nginx/conf.d/lua/x.lua"
        self.assertFalse(self._vhost_changed(True, [lua]))
        self.assertTrue(self._vhost_changed(True, [lua, "/etc/nginx/conf.d/x.conf"]))
        self.assertFalse(self._vhost_changed(False, []))

    def test_the_handler_both_writers_notify_exists(self):
        topics = set()
        for handler in _tasks(ROLES / "svc-prx-openresty" / ROLE_FILE_HANDLERS_MAIN):
            listen = handler.get("listen") or []
            topics.update([listen] if isinstance(listen, str) else listen)
        self.assertIn("reload-openresty", topics)


if __name__ == "__main__":
    unittest.main()
