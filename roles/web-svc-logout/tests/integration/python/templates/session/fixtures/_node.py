from __future__ import annotations

import re
from dataclasses import dataclass
from unittest import mock
from urllib.parse import urlsplit

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

import plugins.lookup.logout_networks as logout_networks_mod
from plugins.filter.network_of import network_of, network_suffix
from utils.cache.files import PROJECT_ROOT

SERVER_HOOK = "roles/sys-front-inj-all/templates/server.conf.j2"
HEADER_HOOK = "roles/sys-svc-proxy/templates/headers/content_security_policy.conf.j2"
APP = "web-app-discourse"
OTHER_APP = "web-app-taiga"
CONDUCTOR = "web-svc-logout"
ISSUER = "web-app-keycloak"
ONION_NODE = f"{'a' * 56}.onion"
DOMAINS = {
    APP: ["forum.example.test", f"forum.{ONION_NODE}"],
    OTHER_APP: ["kanban.example.test", f"kanban.{ONION_NODE}"],
    CONDUCTOR: ["logout.example.test", f"logout.{ONION_NODE}"],
    ISSUER: ["auth.example.test", f"auth.{ONION_NODE}"],
}
ONION = DOMAINS[APP][1]
LONGEST_SESSION = 36000
CONSENT = "infinito_consent"
LONGEST_SESSION_KEY = "services.keycloak.realm.sso_session_max_lifespan_seconds"
STUBS = {
    "roles/sys-svc-app-control/templates/nginx/paused.conf.j2": "",
    "roles/web-svc-logout/templates/logout-proxy.conf.j2": "",
    "roles/web-svc-logout/templates/backchannel-seal.conf.j2": "",
    "roles/sys-svc-proxy/templates/headers/security_headers.lua.j2": "",
}
WITHOUT_THE_WATCH = {
    **STUBS,
    "roles/web-svc-logout/templates/session/watch.conf.j2": "",
    "roles/web-svc-logout/templates/session/issuer.lua.j2": "",
}
BLOCK = re.compile(
    r"(?:rewrite|header_filter)_by_lua_block \{\n(?P<body>.*?)\n\}\n", re.DOTALL
)


@dataclass(frozen=True)
class Node:
    """
    Args:
        domains: per role the vhosts it is served under, canonical first.
        override: ``OIDC_OVERRIDE`` of the inventory.
        tls: whether the clearnet is served over TLS.
        entries: how many entries the memory of the proxy holds.
        stubs: the templates to replace, by path.
    """

    domains: dict[str, list[str]]
    override: dict[str, str]
    tls: bool
    entries: int
    stubs: dict[str, str]

    @property
    def issuer(self) -> str:
        if "URL" in self.override:
            return self.override["URL"]
        return f"https://{self.domains[ISSUER][0]}"

    def vhosts(self) -> list[tuple[str, str]]:
        return [(app, name) for app, names in self.domains.items() for name in names]


NODE = Node(domains=DOMAINS, override={}, tls=True, entries=1000, stubs=STUBS)


def answers_of(node: Node) -> dict[tuple, object]:
    """
    Args:
        node: the node that answers.

    Returns:
        Per lookup and further terms the answer to its first term.
    """
    return {
        ("domain",): lambda app: node.domains[app][0],
        ("network_siblings",): lambda domain: next(
            names for names in node.domains.values() if domain in names
        ),
        ("network_served",): lambda name: any(
            network_of(domain) == name for _, domain in node.vhosts()
        ),
        ("config", LONGEST_SESSION_KEY): lambda _: LONGEST_SESSION,
        ("config", "networks.reachability.handover", False): lambda _: False,
        ("config", "services.tor.enabled", False): lambda _: False,
        ("tls", "url.origin"): lambda app: f"http://{app}",
        ("tls", "enabled"): lambda domain: (
            node.tls and network_of(domain) == "clearnet"
        ),
    }


def environment(node: Node) -> Environment:
    """
    Args:
        node: the node whose vhosts are rendered.
    """
    answers = answers_of(node)

    def logout_networks(*terms):
        loader = mock.MagicMock()
        loader.get.side_effect = lambda name, **_: mock.MagicMock(
            run=lambda args, **_kwargs: [lookup(name, *args)]
        )
        module = logout_networks_mod.LookupModule()
        module._loader = None
        with mock.patch.object(logout_networks_mod, "lookup_loader", loader):
            return module.run(list(terms), variables={"OIDC_OVERRIDE": node.override})[
                0
            ]

    def lookup(name, *terms):
        if name == "logout_networks":
            return logout_networks(*terms)
        if name in ("applications", "domains"):
            return {}
        if name == "path_absolute":
            return "/".join(terms)
        question = (name, *terms[1:])
        if question not in answers:
            raise AssertionError(f"unexpected lookup: {name!r} {terms!r}")
        return answers[question](terms[0])

    env = Environment(
        loader=ChoiceLoader(
            [DictLoader(node.stubs), FileSystemLoader(str(PROJECT_ROOT))]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    env.globals["lookup"] = lookup
    env.filters.update(
        network_of=network_of,
        network_suffix=network_suffix,
        bool=bool,
        urlsplit=lambda url, part: getattr(urlsplit(url), part),
        build_csp_header=lambda *_: "",
    )
    env.tests["file"] = lambda _: False
    return env


def server_hook(node: Node, app: str, domain: str) -> str:
    """
    Args:
        node: the node that serves the vhost.
        app: the role that owns the vhost.
        domain: the vhost.

    Returns:
        The server-level configuration the vhost takes from the injection hook.
    """
    return (
        environment(node)
        .get_template(SERVER_HOOK)
        .render(
            application_id=app,
            domain=domain,
            group_names=[],
            LEGAL_CONSENT_COOKIE=CONSENT,
            inj_enabled={"logout": True, "legal": False},
        )
    )


def header_hook(node: Node, app: str, domain: str) -> str:
    """
    Args:
        node: the node that serves the vhost.
        app: the role that owns the vhost.
        domain: the vhost.

    Returns:
        The header filter of a location of the vhost.
    """
    endpoint = f"{node.issuer}/realms/x/protocol/openid-connect/logout"
    return (
        environment(node)
        .get_template(HEADER_HOOK)
        .render(
            application_id=app,
            domain=domain,
            DOMAIN_PRIMARY="example.test",
            OIDC={"URL": node.issuer, "CLIENT": {"LOGOUT_URL": endpoint}},
            TLS_ENABLED=node.tls,
            webserver_csp_hashes_extra_by_vhost={},
        )
    )


def lua_of(rendered: str) -> str:
    """
    Args:
        rendered: a rendered hook.

    Returns:
        The Lua of its block, empty when it renders none.
    """
    block = BLOCK.search(rendered)
    return block.group("body") if block else ""
