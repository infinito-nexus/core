"""A public adapter surface is served past the SSO gate, a native one is not.

An adapter answers only callers that present its own bearer, so the bearer is
the authentication of its public endpoint. Behind the oauth2 gate a bearer
client would get the login redirect instead, which makes `exposure: public`
unusable for every workstation agent. Every other implementation keeps the
gate, because nothing but the gate stands in front of it.
"""

from __future__ import annotations

import re
import unittest

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from . import PROJECT_ROOT

LOCATION_STUB = (
    "LOCATION {{ location }} GATED={{ sso_proxy_enabled }}\n"
    "{{ webserver_location_extra_configuration }}"
)
LIMITS = {
    "request_bytes": 65536,
    "timeout_seconds": 15,
    "stream_seconds": 300,
    "concurrent_requests": 4,
}
GATED_IMPLEMENTATIONS = ("native", "plugin", "sidecar", "external")


def render(implementation: str, *, sso_gated: bool) -> str:
    """Return `vhost.conf.j2` for a public, enabled surface.

    Args:
        implementation: the `mcp.implementation` value to render under.
        sso_gated: whether the vhost sits behind the oauth2 gate.
    """
    values = {
        "mcp.endpoint.path": "/mcp",
        "mcp.adapter.upstream_path": "",
        "mcp.exposure": "public",
        "mcp.enabled": True,
        "mcp.limits": LIMITS,
        "mcp.implementation": implementation,
    }
    sso_values = {"is_proxy_gated": sso_gated, "oauth2_acl": []}

    def lookup(kind, *args, **_kw):
        if kind == "config":
            return values.get(args[1], args[2] if len(args) > 2 else None)
        if kind == "sso":
            return sso_values.get(args[1], "")
        return ""

    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader(
                    {
                        "roles/sys-svc-proxy/templates/location/html.conf.j2": LOCATION_STUB,
                    }
                ),
                FileSystemLoader(str(PROJECT_ROOT)),
                FileSystemLoader(
                    str(PROJECT_ROOT / "roles/sys-svc-proxy/templates/mcp")
                ),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["regex_replace"] = lambda value, pattern, repl="": re.sub(
        pattern, repl, value
    )
    env.filters["regex_escape"] = re.escape
    env.filters["bool"] = lambda value: (
        value
        if isinstance(value, bool)
        else str(value).strip().lower() in {"true", "1", "yes", "on"}
    )
    return env.get_template("vhost.conf.j2").render(
        application_id="web-app-mirofish", lookup=lookup
    )


class TestPublicSurfaceGate(unittest.TestCase):
    def test_a_public_adapter_behind_the_gate_is_served_ungated(self):
        rendered = render("adapter", sso_gated=True)
        self.assertIn("LOCATION /mcp GATED=False", rendered)

    def test_every_other_public_surface_behind_the_gate_keeps_the_gate(self):
        for implementation in GATED_IMPLEMENTATIONS:
            with self.subTest(implementation=implementation):
                rendered = render(implementation, sso_gated=True)
                self.assertIn("LOCATION /mcp GATED=True", rendered)

    def test_a_public_adapter_without_a_gate_stays_ungated(self):
        rendered = render("adapter", sso_gated=False)
        self.assertIn("LOCATION /mcp GATED=False", rendered)


class TestUngatedAdapterIsRateLimited(unittest.TestCase):
    def test_the_ungated_location_carries_the_per_ip_limits(self):
        rendered = render("adapter", sso_gated=True)
        zone = "mcp_web_app_mirofish"
        for directive in (
            f"limit_req  zone={zone}_req burst={LIMITS['concurrent_requests']} nodelay;",
            f"limit_conn {zone}_conn {LIMITS['concurrent_requests']};",
            "limit_req_status  429;",
            "limit_conn_status 429;",
        ):
            with self.subTest(directive=directive):
                self.assertIn(directive, rendered)


if __name__ == "__main__":
    unittest.main()
