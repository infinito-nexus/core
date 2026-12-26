# covers: roles/web-svc-logout/** roles/sys-svc-webserver-core/templates/nginx.conf.j2 roles/sys-front-inj-all/templates/server.conf.j2 roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2 plugins/lookup/logout_networks.py plugins/filter/network_of.py utils/networks/** utils/install/interpreters.py
from __future__ import annotations

import re
import unittest
from dataclasses import replace

from utils.cache.files import PROJECT_ROOT, read_text

from .fixtures._node import (
    APP,
    CONDUCTOR,
    DOMAINS,
    ISSUER,
    NODE,
    ONION,
    WITHOUT_THE_WATCH,
    Node,
    header_hook,
    server_hook,
)

PROXY_CONFIGURATION = str(
    PROJECT_ROOT / "roles/sys-svc-webserver-core/templates/nginx.conf.j2"
)


def hooks(node: Node, app: str, domain: str) -> list[str]:
    """
    Args:
        node: the node that serves the vhost.
        app: the role that owns the vhost.
        domain: the vhost.

    Returns:
        The lines both hooks render for the vhost, without the empty ones.
    """
    rendered = server_hook(node, app, domain) + header_hook(node, app, domain)
    return [line for line in rendered.splitlines() if line.strip()]


def watched(node: Node) -> set[str]:
    """
    Args:
        node: the node whose vhosts are rendered.

    Returns:
        The vhosts whose configuration the session watch changes.
    """
    bare = replace(node, stubs=WITHOUT_THE_WATCH)
    return {
        domain
        for app, domain in node.vhosts()
        if hooks(node, app, domain) != hooks(bare, app, domain)
    }


class TestWhereTheWatchRuns(unittest.TestCase):
    EVERY_PART = frozenset(
        {
            DOMAINS[CONDUCTOR][0],
            DOMAINS[ISSUER][0],
            *(names[1] for names in DOMAINS.values()),
        }
    )

    def test_the_proxy_declares_the_memory_the_hooks_use(self):
        used = {
            name
            for app, domain in NODE.vhosts()
            for name in re.findall(
                r"ngx\.shared\.(\w+)", "\n".join(hooks(NODE, app, domain))
            )
        }
        declared = re.findall(
            r"^\s*lua_shared_dict (\w+) ", read_text(PROXY_CONFIGURATION), re.MULTILINE
        )
        self.assertEqual(len(used), 1)
        self.assertLessEqual(used, set(declared))

    def test_a_node_on_two_networks_watches_the_one_the_conductor_cannot_reach(self):
        self.assertEqual(watched(NODE), self.EVERY_PART)

    def test_an_app_that_serves_the_other_network_only_is_watched(self):
        node = replace(NODE, domains={**DOMAINS, APP: [ONION]})
        self.assertIn(ONION, watched(node))

    def test_a_service_off_the_onion_switches_no_part_off(self):
        for role in (CONDUCTOR, ISSUER):
            with self.subTest(role=role):
                node = replace(NODE, domains={**DOMAINS, role: DOMAINS[role][:1]})
                self.assertEqual(watched(node), self.EVERY_PART - {DOMAINS[role][1]})

    def test_a_node_on_one_network_renders_as_without_the_watch(self):
        for index in (0, 1):
            with self.subTest(index=index):
                single = {app: [names[index]] for app, names in DOMAINS.items()}
                self.assertEqual(watched(replace(NODE, domains=single)), set())

    def test_an_external_issuer_runs_no_watch(self):
        external = {"URL": "https://idp.example"}
        self.assertEqual(watched(replace(NODE, override=external)), set())

    def test_the_server_hook_names_no_address(self):
        for app, domain in NODE.vhosts():
            with self.subTest(app=app, domain=domain):
                rendered = server_hook(NODE, app, domain)
                self.assertNotIn(".onion", rendered)
                self.assertNotIn("example.test", rendered)


if __name__ == "__main__":
    unittest.main()
