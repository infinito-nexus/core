from __future__ import annotations

from urllib.parse import urlsplit

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT
from utils.networks.proxy import render_proxy_pass
from utils.networks.reachability import network_of

TEMPLATE = "roles/web-app-hermes/templates/proxy.conf.j2"
DOMAIN = "agent.example"
API_PORT = 8092
WEBAPP_PORT = 8501
WHITELIST = ["/v1/", "/health"]
GATE = "SSO_GATE;"
IDENTITY_STRIPS = "IDENTITY_STRIPS;"
PLATFORM_POLICY = "PLATFORM_POLICY;"
HSTS = "max-age=1"

PROXY = "roles/sys-svc-proxy/templates"
SERVER_HOOKS = "roles/sys-front-inj-all/templates/server.conf.j2"
STUBBED_INCLUDES = {
    f"{PROXY}/cdn.conf.j2": "",
    f"{PROXY}/headers/buffers.conf.j2": "",
    f"{PROXY}/headers/content_security_policy.conf.j2": f"{PLATFORM_POLICY}\n",
    f"{PROXY}/headers/access_control_allow.conf.j2": "",
    f"{PROXY}/headers/forwarded.conf.j2": "",
    f"{PROXY}/headers/identity_request_strips.conf.j2": f"{IDENTITY_STRIPS}\n",
    f"{PROXY}/headers/upstream_strips.conf.j2": "",
    f"{PROXY}/mcp/vhost.conf.j2": "",
    "roles/sys-front-inj-all/templates/location.lua.j2": "",
    SERVER_HOOKS: "",
    "roles/sys-front-tls/templates/nginx_ssl_header.j2": "",
    "roles/web-app-keycloak/templates/sso_proxy/endpoint.conf.j2": "",
    "roles/web-app-keycloak/templates/sso_proxy/following_directives.conf.j2": f"{GATE}\n",
    "roles/web-app-prometheus/templates/nginx/locations.conf.j2": "",
    "roles/web-svc-seaweedfs/templates/nginx/locations.conf.j2": "",
}


def _lookup(deployment_mode: str, gated: bool, tls: bool):
    """Args:
    deployment_mode: the mode `proxy_pass` renders for.
    gated: whether the single sign-on gate stands in front.
    tls: whether the domain is served over https.
    """
    sso = {
        "is_proxy_gated": gated,
        "oauth2_acl": {"whitelist": WHITELIST},
        "oauth2_restricted_locations": [],
    }

    def lookup(kind: str, *args: object, **kwargs: object) -> object:
        if kind == "sso":
            return sso[str(args[1])]
        if kind == "config":
            return args[2]
        if kind == "tls":
            return tls
        if kind == "applications":
            return {}
        if kind == "domain":
            return DOMAIN
        if kind == "network_handover":
            return False
        if kind == "proxy_pass":
            return render_proxy_pass(
                f"127.0.0.1:{kwargs['local_port']}",
                deployment_mode,
                tail=str(kwargs["tail"]),
            )
        raise AssertionError(f"unexpected lookup({kind!r}, ...)")

    return lookup


def render_vhost(
    gated: bool,
    deployment_mode: str = "compose",
    tls: bool = True,
    webui: bool = True,
    networks: list[str] | None = None,
    domain: str = DOMAIN,
    includes: dict[str, str] | None = None,
) -> str:
    """Args:
        gated: whether the single sign-on gate stands in front.
        deployment_mode: the mode `proxy_pass` renders for.
        tls: whether the domain is served over https.
        webui: value of HERMES_WEBUI_ENABLED.
        networks: value of HERMES_ALLOWED_NETWORKS.
        domain: the domain the vhost serves.
        includes: template texts by path that replace a stubbed include.

    Returns:
        The rendered vhost.
    """
    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({**STUBBED_INCLUDES, **(includes or {})}),
                FileSystemLoader(str(PROJECT_ROOT)),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
        trim_blocks=True,
    )
    env.filters["bool"] = bool
    env.filters["security_headers"] = lambda *_args: {"hsts": HSTS}
    env.filters["entity_name"] = lambda value: value.rsplit("-", 1)[-1]
    env.filters["network_of"] = network_of
    env.filters["urlsplit"] = lambda url, part: getattr(urlsplit(url), part)
    return env.get_template(TEMPLATE).render(
        application_id="web-app-hermes",
        domain=domain,
        http_port=API_PORT,
        lookup=_lookup(deployment_mode, gated, tls),
        OIDC={"URL": "https://auth.example"},
        WEBSERVER_SECURITY_HEADERS={},
        HERMES_ALLOWED_NETWORKS=networks or [],
        HERMES_WEBUI_ENABLED=webui,
        HERMES_PORT_INTERNAL=8642,
        HERMES_WEBUI_PORT_LOCAL=WEBAPP_PORT,
        HERMES_WEBUI_PORT_INTERNAL=9120,
    )
