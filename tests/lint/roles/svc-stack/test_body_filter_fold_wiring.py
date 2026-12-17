from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

STACK = PROJECT_ROOT / "roles" / "svc-stack"
VHOST = STACK / "tasks" / "proxy" / "vhost.yml"
SETTLE = STACK / "tasks" / "proxy" / "settle.yml"
INJ_STANDALONE = (
    PROJECT_ROOT / "roles" / "sys-front-inj-all" / "tasks" / "standalone.yml"
)
LUA_PATH = "lookup('nginx', 'files.lua', front_proxy_domain)"


def _tasks(path):
    return load_yaml_any(str(path)) or []


def _named(tasks, prefix):
    return next(t for t in tasks if str(t.get("name", "")).startswith(prefix))


def _flat(text):
    return " ".join(str(text).split())


class TestTheVhostWriteCarriesTheLua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = _tasks(VHOST)
        cls.deploy = _named(cls.tasks, "🚀 Deploy NGINX config")
        cls.files = _flat(cls.deploy["stack_host_contents"]["files"])

    def test_the_lua_is_the_first_file_and_skipped_off_the_stack_host(self):
        lua = self.files.index(LUA_PATH)
        self.assertLess(lua, self.files.index("protocol='http'"))
        self.assertLess(lua, self.files.index("front_proxy_domain_conf_dst_resolved"))

    def test_the_lua_renders_from_the_template_the_action_rendered(self):
        inj = _named(_tasks(INJ_STANDALONE), "📄 Render body_filter Lua")
        self.assertEqual(
            _flat(inj["stack_host_template"]["dest"]),
            "{{ " + LUA_PATH.replace("front_proxy_domain", "domain") + " }}",
        )

    def test_mode_handler_and_diff_match_the_action(self):
        inj = _named(_tasks(INJ_STANDALONE), "📄 Render body_filter Lua")
        args = self.deploy["stack_host_contents"]
        self.assertEqual(args["mode"], inj["stack_host_template"]["mode"])
        self.assertEqual(self.deploy["notify"], inj["notify"])
        self.assertEqual(args["diff_paths"], ["{{ " + LUA_PATH + " }}"])

    def test_injection_runs_before_the_write_and_the_settle_after_it(self):
        names = [str(t.get("name", "")) for t in self.tasks]
        order = [
            next(i for i, n in enumerate(names) if n.startswith(prefix))
            for prefix in (
                "📌 CSP/INJ",
                "🚀 Deploy NGINX config",
                "🔄 Reload and re-check",
            )
        ]
        self.assertEqual(order, sorted(order))

    def test_the_settle_reloads_then_rechecks_a_changed_vhost(self):
        settle = _tasks(SETTLE)
        names = [str(t.get("name", "")) for t in settle]
        order = [
            next(i for i, n in enumerate(names) if n.startswith(prefix))
            for prefix in ("🔄 Restart Webserver", "🔁 Re-check")
        ]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
