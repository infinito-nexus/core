# covers: roles/sys-svc-webserver-core/** roles/sys-svc-webserver-core/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-prx-openresty/meta/services.yml
from __future__ import annotations

import re
import unittest
from urllib.parse import unquote_plus

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.network_of import network_suffix
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT
from ._nginx_map import mapped
from ._request_samples import FALSE_ALARMS, HARMLESS_TARGETS, attack_targets
from ._token_routes import token_routes

TEMPLATE = "roles/sys-svc-webserver-core/templates/access_log_fields.conf.j2"
SERVICES = PROJECT_ROOT / "roles/svc-prx-openresty" / ROLE_FILE_META_SERVICES
OPENRESTY = load_yaml(SERVICES)["openresty"]
LIMIT = 40
ONION = "b" * 56 + ".onion"
TABLE = {
    "blog.example.org": "web-app-wordpress",
    f"blog.{ONION}": "web-app-wordpress",
    "*.sites.example.org": "web-app-wordpress",
}


def render(kubernetes: bool = False) -> str:
    """Render the file the way Ansible's template module does.

    Args:
        kubernetes: the value of IS_KUBERNETES_MODE.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
        trim_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["network_suffix"] = network_suffix
    env.filters["regex_escape"] = re.escape
    return env.get_template(TEMPLATE).render(
        IS_KUBERNETES_MODE=kubernetes,
        WEBSERVER_PROXY_REQUEST_CLASSES=OPENRESTY["request_classes"],
        WEBSERVER_PROXY_TOKEN_ROUTES=token_routes(),
        WEBSERVER_PROXY_LOG_FIELD_MAX_LENGTH=LIMIT,
        lookup={"vhost_applications": TABLE}.__getitem__,
    )


RENDERED = render()


def request_class(target: str) -> str:
    """Return the class of a request whose target reached the decoding.

    Args:
        target: the request target as the client sent it.
    """
    return mapped(
        RENDERED, "infinito_request_class", unquote_plus(unquote_plus(target))
    )


class TestRequestClass(unittest.TestCase):
    def test_every_attack_gets_its_class_encoded_once_and_twice(self):
        for rounds in (1, 2):
            samples = attack_targets(rounds)
            self.assertEqual(
                {name for name, _ in samples}, set(OPENRESTY["request_classes"])
            )
            for name, target in samples:
                with self.subTest(rounds=rounds, target=target):
                    self.assertEqual(request_class(target), name)

    def test_harmless_requests_of_our_applications_get_none(self):
        for target in HARMLESS_TARGETS:
            with self.subTest(target=target):
                self.assertEqual(request_class(target), "-")

    def test_the_known_false_alarms_keep_their_class(self):
        for target, name in FALSE_ALARMS.items():
            with self.subTest(target=target):
                self.assertEqual(request_class(target), name)

    def test_a_path_above_the_root_is_recognised_before_any_decoding(self):
        for target in (
            "/../../etc/passwd",
            "/%2e%2e/%2e%2e/etc/passwd",
            "/%2E%2E%2F%2E%2E%2Fetc%2Fpasswd",
            "/..%5c..%5cwindows",
            "/%252e%252e%252fetc",
        ):
            with self.subTest(target=target):
                self.assertEqual(
                    mapped(RENDERED, "infinito_request_class", target), "traversal"
                )

    def test_a_request_the_proxy_refuses_early_is_read_from_the_request_line(self):
        for request, target in (
            ("GET /../etc?x=1 HTTP/1.1", "/../etc?x=1"),
            ("PROPFIND /%2e%2e/ HTTP/1.0", "/%2e%2e/"),
        ):
            with self.subTest(request=request):
                self.assertEqual(
                    mapped(RENDERED, "infinito_request_text", request), target
                )


class TestApplicationName(unittest.TestCase):
    def test_every_name_of_the_table_carries_its_application(self):
        for name, app in TABLE.items():
            with self.subTest(name=name):
                self.assertEqual(mapped(RENDERED, "infinito_app", name), app)

    def test_the_default_server_carries_a_dash(self):
        self.assertEqual(mapped(RENDERED, "infinito_app", "_"), "-")


class TestOnionMark(unittest.TestCase):
    def test_only_an_onion_host_is_marked(self):
        for host, mark in (
            (f"blog.{ONION}", "onion"),
            (ONION, "onion"),
            ("blog.example.org", "-"),
            ("blog.onion.example.org", "-"),
            ("blogonion", "-"),
            ("_", "-"),
        ):
            with self.subTest(host=host):
                self.assertEqual(mapped(RENDERED, "infinito_onion", host), mark)


class TestLoggedReferer(unittest.TestCase):
    def logged(self, referer: str) -> str:
        return mapped(
            RENDERED,
            "infinito_access_log_referer",
            unquote_plus(unquote_plus(referer)),
        )

    def test_it_loses_query_fragment_credentials_and_tokens(self):
        for referer, expected in (
            ("", "-"),
            ("https://a.example/Main", "https://a.example/Main"),
            ("https://a.example/x?code=s3cr3t&state=s3cr3t", "https://a.example/x"),
            ("https://a.example/x%3Fcode=s3cr3t", "https://a.example/x"),
            ("https://a.example/x%253Fcode=s3cr3t", "https://a.example/x"),
            ("https://a.example/#access_token=s3cr3t", "https://a.example/"),
            ("https://a.example/x%23token=s3cr3t", "https://a.example/x"),
            ("?token=s3cr3t", "-"),
            ("https://alice:s3cr3t@a.example/x", "https://a.example/x"),
            ("https://alice:s3@cr3t@a.example/x", "https://a.example/x"),
            ("https://alice:s3cr3t@", "-"),
            ("https://alice:s3cr3t@?x=1", "-"),
            ("alice:s3cr3t@", "-"),
        ):
            with self.subTest(referer=referer):
                self.assertEqual(self.logged(referer), expected)

    def test_every_spelling_of_a_token_route_is_redacted(self):
        for route in (
            "Password/Reset",
            "password%2Freset",
            "%70assword/reset",
            "password//reset",
            "i/confirm-email",
        ):
            for credentials in ("", "alice:s3cr3t@"):
                referer = f"https://{credentials}a.example/{route}/s3cr3t?x=1"
                with self.subTest(referer=referer):
                    logged = self.logged(referer)
                    self.assertTrue(logged.endswith("/[redacted]"), logged)
                    self.assertNotIn("s3cr3t", logged)

    def test_a_long_referer_is_cut_before_its_token(self):
        logged = self.logged(f"https://a.example/{'x' * 60}/password/reset/s3cr3t")
        self.assertEqual(logged, "https://" + f"a.example/{'x' * 60}"[:LIMIT])

    def test_a_token_route_right_behind_the_scheme_is_redacted(self):
        for route in ("https://password/reset/", "//password/reset/"):
            with self.subTest(route=route):
                self.assertEqual(self.logged(f"{route}s3cr3t"), f"{route}[redacted]")

    def test_slashes_inside_a_token_route_do_not_lengthen_the_referer(self):
        route = f"a.example/password{'/' * 60}"
        logged = self.logged(f"https://{route}reset/s3cr3t")
        self.assertEqual(logged, "https://" + route[:LIMIT])


class TestLoggedLength(unittest.TestCase):
    def test_a_long_method_and_agent_are_cut(self):
        for variable in ("infinito_access_log_method", "infinito_access_log_agent"):
            with self.subTest(variable=variable):
                self.assertEqual(mapped(RENDERED, variable, "A" * 60), "A" * LIMIT)
                self.assertEqual(mapped(RENDERED, variable, "GET"), "GET")

    def test_only_a_plain_protocol_version_is_logged(self):
        for protocol, logged in (
            ("HTTP/1.1", "HTTP/1.1"),
            ("HTTP/2.0", "HTTP/2.0"),
            (f"HTTP/1.{'0' * 14000}1", "-"),
            ("", "-"),
        ):
            with self.subTest(protocol=protocol[:12]):
                self.assertEqual(
                    mapped(RENDERED, "infinito_access_log_protocol", protocol), logged
                )

    def test_a_request_without_a_method_or_an_agent_carries_a_dash(self):
        for variable in ("infinito_access_log_method", "infinito_access_log_agent"):
            with self.subTest(variable=variable):
                self.assertEqual(mapped(RENDERED, variable, ""), "-")


if __name__ == "__main__":
    unittest.main()
