from __future__ import annotations

import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.security_headers import FilterModule
from tests.utils.role.listeners import listen_targets, render_template
from utils.tls.common import resolve_enabled

from . import PROJECT_ROOT

TEMPLATE = "roles/sys-front-tls/templates/nginx_ssl_header.j2"
REDIRECT = "roles/sys-front-tls/templates/http.conf.j2"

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
    ipv4_only: bool = False,
) -> str:
    """Return the TLS server header of one vhost.

    Args:
        application_id: the app the vhost belongs to, or a redirect domain.
        override: the app's ``server.security_headers`` block.
        http2: the value of ``WEBSERVER_HTTP2_ENABLED``.
        ipv4_only: whether the kernel of the host serves no IPv6.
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
    env.filters["bool"] = bool
    return env.get_template(TEMPLATE).render(
        application_id=application_id,
        domain=PRIMARY_DOMAINS[application_id],
        lookup=lookup,
        WEBSERVER_SECURITY_HEADERS=PLATFORM,
        WEBSERVER_HTTP2_ENABLED=http2,
        NETWORK_KERNEL_IPV6=not ipv4_only,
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


SNI_GUARD = re.compile(
    r'^set \$(?P<var>\w+) "(?P<key>[^"]*)";\n'
    r'if \(\$(?P=var) !~\* "(?P<regex>[^"]*)"\) \{\n'
    r"\s*return (?P<status>\d+);\n\}$",
    re.MULTILINE,
)


def sni_guard_status(rendered: str, sni: str, host: str) -> int:
    """Args:
        rendered: the rendered TLS server header.
        sni: the TLS SNI, ``$ssl_server_name``; empty when the client sent none.
        host: nginx's ``$host``: the request host, lowercased, without port.

    Returns:
        The guard's status when it refuses the request, else 0.
    """
    guards = list(SNI_GUARD.finditer(rendered))
    if not guards:
        return 0
    (guard,) = guards
    key = guard["key"].replace("$ssl_server_name", sni).replace("$host", host)
    if re.search(guard["regex"], key, re.IGNORECASE):
        return 0
    return int(guard["status"])


class TestSniHostGuard(unittest.TestCase):
    def setUp(self):
        self.tls = render("web-app-x", {})

    def test_a_host_equal_to_the_sni_passes(self):
        self.assertEqual(
            sni_guard_status(self.tls, "x.example.org", "x.example.org"), 0
        )

    def test_a_host_naming_another_vhost_is_misdirected(self):
        self.assertEqual(
            sni_guard_status(self.tls, "x.example.org", "internal.example.org"), 421
        )

    def test_a_host_sharing_only_a_prefix_or_suffix_is_misdirected(self):
        for host in ("x.example.org.evil", "ax.example.org", "x.example.or"):
            with self.subTest(host=host):
                self.assertEqual(sni_guard_status(self.tls, "x.example.org", host), 421)

    def test_the_comparison_ignores_case(self):
        self.assertEqual(
            sni_guard_status(self.tls, "X.Example.ORG", "x.example.org"), 0
        )

    def test_a_trailing_dot_on_the_sni_passes(self):
        self.assertEqual(
            sni_guard_status(self.tls, "x.example.org.", "x.example.org"), 0
        )

    def test_a_request_without_sni_is_misdirected(self):
        self.assertEqual(sni_guard_status(self.tls, "", "x.example.org"), 421)

    def test_a_plain_http_vhost_has_no_sni_guard(self):
        rendered = render("web-app-onion", {})
        self.assertIsNone(SNI_GUARD.search(rendered))
        self.assertNotIn("ssl_server_name", rendered)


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


class TestHttp2(unittest.TestCase):
    def test_a_tls_vhost_serves_no_http2_while_the_switch_is_off(self):
        self.assertNotIn("http2", render("web-app-x", {}))

    def test_a_tls_vhost_serves_http2_once_the_switch_is_on(self):
        self.assertIn("\nhttp2 on;\n", render("web-app-x", {}, http2=True))


class TestListeners(unittest.TestCase):
    def test_a_host_without_ipv6_gets_no_ipv6_listener(self):
        for application_id, port in (("web-app-x", "443"), ("web-app-onion", "80")):
            with self.subTest(application_id=application_id):
                self.assertEqual(
                    [port, f"[::]:{port}"], listen_targets(render(application_id, {}))
                )
                self.assertEqual(
                    [port],
                    listen_targets(render(application_id, {}, ipv4_only=True)),
                )

    def test_the_redirect_to_https_follows_the_kernel_too(self):
        for kernel_ipv6, targets in ((True, ["80", "[::]:80"]), (False, ["80"])):
            with self.subTest(kernel_ipv6=kernel_ipv6):
                rendered = render_template(REDIRECT, kernel_ipv6=kernel_ipv6)
                self.assertEqual(targets, listen_targets(rendered))


if __name__ == "__main__":
    unittest.main()
