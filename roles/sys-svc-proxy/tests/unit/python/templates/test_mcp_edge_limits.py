# covers: roles/sys-svc-proxy/** roles/sys-svc-proxy/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-moodle/meta/mcp.yml roles/web-app-nextcloud/meta/mcp.yml roles/web-app-wordpress/meta/mcp.yml
"""The edge limits a public MCP surface is served behind.

Every role declares seven `mcp.limits`, and the adapter enforces five of them
on its own request path. Two only ever bite at the reverse proxy:
`concurrent_requests`, which no adapter sees until a connection already
occupies a thread, and `stream_seconds`, which bounds a held stream the
adapter never holds. These templates are where the declaration becomes an
nginx directive, so the values are pinned here rather than merely rendered.
"""

from __future__ import annotations

import ipaddress
import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_MCP

from . import PROJECT_ROOT

TEMPLATE_DIR = PROJECT_ROOT / "roles/sys-svc-proxy/templates/mcp"

PUBLIC_ROLES = ("web-app-moodle", "web-app-wordpress")


def declared_limits(role: str) -> dict:
    """Return a role's own `mcp.limits`, as its meta declares them.

    Args:
        role: the role directory name.
    """
    return load_yaml(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_MCP)["limits"]


def render(name: str, **context) -> str:
    """Return one template rendered with a stubbed `config` lookup.

    Args:
        name: template file name inside the MCP template directory.
        context: variables the template reads.
    """
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    return env.get_template(name).render(**context)


class TestZones(unittest.TestCase):
    def test_the_rate_follows_the_declared_concurrency(self):
        limits = declared_limits("web-app-moodle")
        rendered = render(
            "zones.conf.j2",
            application_id="web-app-moodle",
            lookup=lambda *_a, **_k: limits,
        )
        self.assertIn(
            f"rate={limits['concurrent_requests']}r/s",
            rendered,
        )

    def test_each_role_gets_a_zone_name_of_its_own(self):
        rendered = render(
            "zones.conf.j2",
            application_id="web-app-moodle",
            lookup=lambda *_a, **_k: declared_limits("web-app-moodle"),
        )
        self.assertIn("zone=mcp_web_app_moodle_req:10m", rendered)
        self.assertIn("zone=mcp_web_app_moodle_conn:10m", rendered)

    def test_the_two_zone_kinds_never_share_a_name(self):
        """nginx refuses a `limit_conn_zone` reusing a `limit_req_zone` name."""
        rendered = render(
            "zones.conf.j2",
            application_id="web-app-nextcloud",
            lookup=lambda *_a, **_k: declared_limits("web-app-nextcloud"),
        )
        names = [
            part.split(":", 1)[0]
            for line in rendered.splitlines()
            for part in line.split()
            if part.startswith("zone=")
        ]
        self.assertEqual(len(names), len(set(names)))

    def test_every_public_role_renders_a_zone_pair(self):
        for role in PUBLIC_ROLES:
            with self.subTest(role=role):
                rendered = render(
                    "zones.conf.j2",
                    application_id=role,
                    lookup=lambda *_a, _r=role, **_k: declared_limits(_r),
                )
                self.assertIn("limit_req_zone", rendered)
                self.assertIn("limit_conn_zone", rendered)


def rate_key(address: str) -> bytes:
    """Return the zone key nginx derives from one client address.

    Args:
        address: the client address as text; nginx keys on its packed form.
    """
    rendered = render(
        "zones.conf.j2",
        application_id="web-app-moodle",
        lookup=lambda *_a, **_k: declared_limits("web-app-moodle"),
    )
    source = re.search(r'"~(?P<pattern>[^"]+)"\s+\$1;', rendered)["pattern"]
    pattern = re.compile(source.replace("(?s)", "").encode(), re.DOTALL)
    packed = ipaddress.ip_address(address).packed
    matched = pattern.match(packed)
    return matched.group(1) if matched else packed


class TestRateKey(unittest.TestCase):
    def test_both_zones_key_on_the_derived_address(self):
        rendered = render(
            "zones.conf.j2",
            application_id="web-app-moodle",
            lookup=lambda *_a, **_k: declared_limits("web-app-moodle"),
        )
        self.assertIn("map $binary_remote_addr $mcp_web_app_moodle_key {", rendered)
        self.assertIn("  default $binary_remote_addr;\n}", rendered)
        self.assertIn("limit_req_zone  $mcp_web_app_moodle_key ", rendered)
        self.assertIn("limit_conn_zone $mcp_web_app_moodle_key ", rendered)

    def test_one_ipv6_64_shares_one_bucket(self):
        keys = {
            rate_key(address)
            for address in (
                "2001:db8:1:2::1",
                "2001:db8:1:2:ffff:ffff:ffff:ffff",
                "2001:db8:1:2:a00:ff:fe0a:ff",
                "2001:db8:1:2:0:a:0:0",
            )
        }
        self.assertEqual(keys, {bytes.fromhex("20010db800010002")})

    def test_neighbouring_ipv6_64s_get_their_own_buckets(self):
        self.assertNotEqual(rate_key("2001:db8:1:2::1"), rate_key("2001:db8:1:3::1"))

    def test_ipv4_keys_stay_the_full_address(self):
        for address in ("203.0.113.10", "10.10.10.10", "192.0.2.1"):
            with self.subTest(address=address):
                self.assertEqual(
                    rate_key(address), ipaddress.ip_address(address).packed
                )

    def test_an_ipv4_key_never_collides_with_an_ipv6_one(self):
        self.assertNotEqual(
            len(rate_key("203.0.113.10")), len(rate_key("2001:db8:1:2::1"))
        )


class TestDirectives(unittest.TestCase):
    def context(self, role: str) -> dict:
        return {
            "mcp_zone": "mcp_" + role.replace("-", "_"),
            "mcp_limits": declared_limits(role),
        }

    def test_the_connection_ceiling_is_the_declared_concurrency(self):
        limits = declared_limits("web-app-nextcloud")
        rendered = render("directives.conf.j2", **self.context("web-app-nextcloud"))
        self.assertIn(
            f"limit_conn mcp_web_app_nextcloud_conn {limits['concurrent_requests']};",
            rendered,
        )

    def test_the_burst_matches_the_ceiling_so_a_legal_client_is_never_delayed(self):
        limits = declared_limits("web-app-moodle")
        rendered = render("directives.conf.j2", **self.context("web-app-moodle"))
        self.assertIn(
            f"burst={limits['concurrent_requests']} nodelay;",
            rendered,
        )

    def test_a_refusal_is_429_rather_than_the_nginx_default_503(self):
        """503 reads as an outage; a client that backs off needs 429."""
        rendered = render("directives.conf.j2", **self.context("web-app-moodle"))
        self.assertIn("limit_req_status  429;", rendered)
        self.assertIn("limit_conn_status 429;", rendered)

    def test_the_directives_reference_the_zones_the_zone_file_declares(self):
        for role in PUBLIC_ROLES:
            with self.subTest(role=role):
                zone = "mcp_" + role.replace("-", "_")
                zones = render(
                    "zones.conf.j2",
                    application_id=role,
                    lookup=lambda *_a, _r=role, **_k: declared_limits(_r),
                )
                directives = render("directives.conf.j2", **self.context(role))
                self.assertIn(f"zone={zone}_req:", zones)
                self.assertIn(f"zone={zone}_req ", directives)
                self.assertIn(f"zone={zone}_conn:", zones)
                self.assertIn(f"{zone}_conn ", directives)


if __name__ == "__main__":
    unittest.main()
