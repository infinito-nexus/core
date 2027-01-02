# covers: plugins/lookup/openpost_relay_domains.py plugins/lookup/bind_any.py utils/networks/render.py roles/web-app-openpost/templates/relay.conf.j2 tests/utils/templating.py
from __future__ import annotations

import ipaddress
import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.lookup.openpost_relay_domains import relay_domains
from tests.utils.templating import bind_any
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.networks.render import render_compose_networks
from utils.roles.mapping import ROLE_FILE_META_NETWORKS, ROLE_FILE_META_SERVICES

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openpost"
RELAY = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVICES))["relay"]
SUBNET = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_NETWORKS))["local"]["subnet"]
OWN = "publish.example.test"
DOMAINS = {
    "web-app-mastodon": "microblog.example.test",
    "web-app-pixelfed": "picture.example.test",
    "web-app-peertube": "video.example.test",
}
PROXY = "host.docker.internal:8443"


class Relay:
    def __init__(self, deployed: set[str]) -> None:
        """
        Args:
            deployed: the siblings that run on the server.
        """
        names = relay_domains(
            OWN, RELAY["siblings"], deployed.__contains__, DOMAINS.__getitem__, ""
        )
        environment = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        self.config = environment.from_string(
            read_text(str(ROLE_DIR / "templates/relay.conf.j2"))
        ).render(
            application_id="web-app-openpost",
            lookup=lambda _kind, _role, path: RELAY["ports"]["internal"][
                path.rsplit(".", 1)[1]
            ],
            query=lambda _kind, *terms, **options: bind_any(False)(*terms, **options),
            OPENPOST_RELAY_DOMAINS=names,
            OPENPOST_RELAY_UPSTREAM_HOST="host.docker.internal",
            OPENPOST_RELAY_UPSTREAM_PORT=8443,
            OPENPOST_RELAY_UPSTREAM_HTTP_PORT=8080,
            OPENPOST_RELAY_CONNECT_TIMEOUT="5s",
        )

    def upstream(self, server_name: str) -> str:
        mapping = re.search(
            r"map \$ssl_preread_server_name \S+ \{(.*?)\}", self.config, re.DOTALL
        )
        entries = dict(re.findall(r"(\S+) (\S+);", mapping[1]))
        chosen = entries.get(server_name.lower(), entries["default"])
        servers = re.search(rf"upstream {chosen} \{{\s*server (\S+);", self.config)
        return servers[1]


class TestRelay(unittest.TestCase):
    def test_every_sibling_on_the_server_reaches_the_shared_proxy(self) -> None:
        relay = Relay(set(RELAY["siblings"]))
        for domain in (OWN, *DOMAINS.values()):
            self.assertEqual(relay.upstream(domain), PROXY, domain)

    def test_a_sibling_the_server_lacks_is_refused_and_the_others_go_on(self) -> None:
        for missing, role in RELAY["siblings"].items():
            relay = Relay(set(RELAY["siblings"]) - {missing})
            present = set(DOMAINS.values()) - {DOMAINS[role]} | {OWN}
            with self.subTest(missing=missing):
                self.assertNotEqual(relay.upstream(DOMAINS[role]), PROXY)
                self.assertEqual({relay.upstream(name) for name in present}, {PROXY})

    def test_a_server_without_any_sibling_keeps_its_own_domain(self) -> None:
        relay = Relay(set())
        self.assertEqual(relay.upstream(OWN), PROXY)
        self.assertNotEqual(relay.upstream(DOMAINS["web-app-mastodon"]), PROXY)

    def test_an_alias_of_a_sibling_is_refused(self) -> None:
        relay = Relay(set(RELAY["siblings"]))
        self.assertNotEqual(relay.upstream("www.microblog.example.test"), PROXY)

    def test_the_relay_names_never_resolve_to_an_ipv6_address(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                default = load_yaml_str(
                    render_compose_networks(
                        application_id="web-app-openpost",
                        deployment_mode=mode,
                        registry={},
                        entity_name=lambda role: role.rsplit("-", 1)[-1],
                        lookup_config=lambda _role, path, fallback: (
                            SUBNET if path == "networks.local.subnet" else fallback
                        ),
                        lookup_database=lambda _role, _key: "",
                    )
                )["networks"]["default"]
                versions = {
                    ipaddress.ip_network(entry["subnet"]).version
                    for entry in default["ipam"]["config"]
                }
                self.assertEqual(versions, {4})
                self.assertFalse(default.get("enable_ipv6", False))
