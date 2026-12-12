from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.network_of import FilterModule as NetworkOf
from plugins.filter.security_headers import FilterModule
from utils.tls.common import resolve_enabled

from . import PROJECT_ROOT

TEMPLATE = "roles/sys-front-tls/templates/nginx_ssl_header.j2"
ONION_LISTEN = "10.208.0.1:16599"
APP_HOST_LISTEN = "0.0.0.0:16599"

PLATFORM = {
    "nosniff": False,
    "referrer_policy": "",
    "permissions_policy": "",
    "hsts": {"max_age": 31536000, "include_subdomains": False, "preload": False},
}

PRIMARY_DOMAINS = {
    "web-app-x": "x.example.org",
    "web-app-onion": "x.abcdefghijklmnop.onion",
    "old.example.org": "old.example.org",
}


def render(
    application_id: str,
    override: dict,
    http2: bool = False,
    edge_listen: str = ONION_LISTEN,
) -> str:
    """Return the TLS server header of one vhost.

    Args:
        application_id: the app the vhost belongs to, or a redirect domain.
        override: the app's ``server.security_headers`` block.
        http2: the value of ``WEBSERVER_HTTP2_ENABLED``.
        edge_listen: ``ACCESS_ONION_LISTEN`` of the edge host.
    """
    applications = {
        app: {"server": {"security_headers": override}}
        for app in ("web-app-x", "web-app-onion")
    }
    apps_by_domain = {domain: app for app, domain in PRIMARY_DOMAINS.items()}

    def lookup(kind, *args, **_kw):
        if kind == "applications":
            return applications
        if kind == "tls":
            term, want = args
            app = apps_by_domain.get(term, term)
            enabled = resolve_enabled(
                applications.get(app, {}), True, primary_domain=PRIMARY_DOMAINS[app]
            )
            return {"enabled": enabled, "ports.web": 443 if enabled else 80}[want]
        if kind == "cert":
            return f"/etc/certs/{args[0]}/{args[1]}"
        raise AssertionError(f"unexpected lookup {kind!r}")

    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters.update(FilterModule().filters())
    env.filters.update(NetworkOf().filters())
    env.filters["bool"] = bool
    return env.get_template(TEMPLATE).render(
        application_id=application_id,
        domain=PRIMARY_DOMAINS[application_id],
        lookup=lookup,
        WEBSERVER_SECURITY_HEADERS=PLATFORM,
        WEBSERVER_HTTP2_ENABLED=http2,
        ACCESS_EDGE_HOST="edge-1",
        hostvars={"edge-1": {"ACCESS_ONION_LISTEN": edge_listen}},
        ACCESS_ONION_LISTEN=APP_HOST_LISTEN,
    )


def hsts(rendered: str) -> list[str]:
    """Return every Strict-Transport-Security value the header adds.

    Args:
        rendered: the rendered TLS server header.
    """
    return re.findall(
        r'^add_header Strict-Transport-Security "([^"]*)" always;$',
        rendered,
        re.MULTILINE,
    )


class TestHsts(unittest.TestCase):
    def test_the_platform_value_is_one_year_without_subdomains(self):
        self.assertEqual(hsts(render("web-app-x", {})), ["max-age=31536000"])

    def test_include_subdomains_and_preload_are_opt_in_per_app(self):
        rendered = render(
            "web-app-x", {"hsts": {"include_subdomains": True, "preload": True}}
        )
        self.assertEqual(
            hsts(rendered), ["max-age=31536000; includeSubDomains; preload"]
        )

    def test_a_redirect_vhost_sends_the_platform_value(self):
        self.assertEqual(hsts(render("old.example.org", {})), ["max-age=31536000"])

    def test_an_onion_vhost_sends_no_hsts_even_when_opted_in(self):
        rendered = render("web-app-onion", {"hsts": {"include_subdomains": True}})
        self.assertNotIn("Strict-Transport-Security", rendered)
        self.assertNotIn("ssl", rendered)


class TestCookieFlags(unittest.TestCase):
    def test_a_plain_http_vhost_strips_secure_from_every_upstream_cookie(self):
        self.assertIn("\nproxy_cookie_flags ~ nosecure;\n", render("web-app-onion", {}))

    def test_a_tls_vhost_keeps_the_upstream_cookie_flags(self):
        self.assertNotIn("proxy_cookie_flags", render("web-app-x", {}))


def listens(rendered: str) -> list[str]:
    return re.findall(r"^listen ([^;]+);$", rendered, re.MULTILINE)


class TestOnionListener(unittest.TestCase):
    def test_an_onion_vhost_answers_on_the_onion_listener(self):
        self.assertIn(ONION_LISTEN, listens(render("web-app-onion", {})))

    def test_a_clearnet_vhost_never_answers_on_the_onion_listener(self):
        for application_id in ("web-app-x", "old.example.org"):
            with self.subTest(application_id=application_id):
                self.assertNotIn(ONION_LISTEN, listens(render(application_id, {})))

    def test_the_edge_host_decides_the_onion_listener(self):
        self.assertNotIn(APP_HOST_LISTEN, listens(render("web-app-onion", {})))
        moved = render("web-app-onion", {}, edge_listen="127.0.0.1:16599")
        self.assertIn("127.0.0.1:16599", listens(moved))


class TestHttp2(unittest.TestCase):
    def test_a_tls_vhost_serves_no_http2_while_the_switch_is_off(self):
        self.assertNotIn("http2", render("web-app-x", {}))

    def test_a_tls_vhost_serves_http2_once_the_switch_is_on(self):
        self.assertIn("\nhttp2 on;\n", render("web-app-x", {}, http2=True))


if __name__ == "__main__":
    unittest.main()
