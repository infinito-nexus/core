from __future__ import annotations

import json
import unittest

from jinja2 import Environment, FunctionLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = "roles/web-app-uptime-kuma"
RENDERED = {
    f"{ROLE}/templates/proxy.conf.j2",
    "roles/sys-svc-proxy/templates/vhost/basic.conf.j2",
    "roles/sys-svc-proxy/templates/location/sso_acl.conf.j2",
}
LOCATION = "roles/sys-svc-proxy/templates/location/html.conf.j2"
LOCATION_PROBE = (
    "@@{{ [location, sso_proxy_enabled, webserver_location_extra_configuration | trim]"
    " | to_json }}\n"
)
SECRET = 'proxy_set_header X-Example-Gate "example-secret";'
EMPTY = 'proxy_set_header X-Example-Gate "";'
SLUG = "customers"


def locations(*, gated: bool, public: bool) -> dict[str, tuple[bool, str]]:
    """Render the vhost of the role.

    Args:
        gated: whether the proxy signs people in.
        public: whether the status page is open to visitors.

    Returns:
        Each location with whether it asks for a sign-in and with what it adds
        to the request for the app.
    """
    env = Environment(
        loader=FunctionLoader(
            lambda name: (
                read_text(str(PROJECT_ROOT / name))
                if name in RENDERED
                else LOCATION_PROBE
                if name == LOCATION
                else ""
            )
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    env.filters["to_json"] = json.dumps
    env.filters["urlsplit"] = lambda _url, _part: "auth.example"

    def config(_app, path):
        return {
            "services.uptime-kuma.status_page.slug": SLUG,
            "services.uptime-kuma.status_page.public": public,
        }[path]

    services = load_yaml_any(str(PROJECT_ROOT / ROLE / ROLE_FILE_META_SERVICES))
    whitelist = env.compile_expression(
        services["sso"]["oauth2"]["acl"]["whitelist"]
        .strip()
        .removeprefix("{{")
        .removesuffix("}}")
    )(lookup=lambda _name, *terms: config(*terms))

    def lookup(name, *terms, **_kwargs):
        if name == "sso":
            return {
                "is_proxy_gated": gated,
                "oauth2_acl": {"whitelist": whitelist},
                "oauth2_restricted_locations": [],
            }[terms[1]]
        if name == "domain":
            return "status.example"
        if name == "network_handover":
            return False
        raise AssertionError(f"the template calls an unexpected lookup: {name!r}")

    rendered = env.get_template(f"{ROLE}/templates/proxy.conf.j2").render(
        lookup=lookup,
        application_id="web-app-uptime-kuma",
        domain="status.example",
        http_port=1,
        proxy_internal_port="",
        webserver_location_extra_configuration="",
        OIDC={"URL": "https://auth.example"},
        UPTIME_KUMA_GATE_HEADER="X-Example-Gate",
        UPTIME_KUMA_GATE_SECRET="example-secret",
    )
    probes = [
        json.loads(line.strip().removeprefix("@@"))
        for line in rendered.splitlines()
        if line.strip().startswith("@@")
    ]
    return {name: (asks, extra) for name, asks, extra in probes}


class TestProxyGate(unittest.TestCase):
    def test_a_closed_page_leaves_nothing_open(self):
        self.assertEqual(locations(gated=True, public=False), {"/": (True, SECRET)})

    def test_a_visitor_reaches_the_app_without_the_secret_even_with_one_of_their_own(
        self,
    ):
        found = locations(gated=True, public=True)
        self.assertEqual(found.pop("/"), (True, SECRET))
        self.assertEqual(set(found.values()), {(False, EMPTY)})

    def test_only_the_one_status_page_is_open(self):
        opened = [
            name
            for name in locations(gated=True, public=True)
            if name.split()[-1].startswith(("/status", "/api"))
        ]
        self.assertEqual(
            opened,
            [
                f"= /status/{SLUG}",
                f"= /api/status-page/{SLUG}",
                f"/api/status-page/{SLUG}/",
                f"= /api/status-page/heartbeat/{SLUG}",
            ],
        )

    def test_without_the_gate_the_secret_stays_home(self):
        self.assertEqual(locations(gated=False, public=False), {"/": (False, "")})


if __name__ == "__main__":
    unittest.main()
