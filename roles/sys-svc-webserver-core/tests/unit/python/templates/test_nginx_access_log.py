# covers: roles/sys-svc-webserver-core/** roles/sys-svc-webserver-core/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-proxy/templates/headers/buffers.conf.j2 roles/svc-prx-openresty/meta/services.yml
"""The front proxy's access log keeps no tokens from URLs."""

from __future__ import annotations

import re
import unittest
from urllib.parse import unquote

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import PROJECT_ROOT
from ._nginx_map import mapped
from ._token_routes import token_routes

TEMPLATE = "roles/sys-svc-webserver-core/templates/nginx.conf.j2"

LEAKING_VARIABLE = re.compile(
    r"\$\{?(request|request_uri|args|query_string|is_args|arg_\w+|http_referer|http_user_agent|request_method|remote_user|server_protocol)\b"
)

REDACTED_PATH = "$infinito_access_log_path"

METHOD = "$infinito_access_log_method"

PROTOCOL = "$infinito_access_log_protocol"

MODES = {"debug": True, "production": False}

DEBUG_SWITCH = ("sys-svc-webserver-core",)


def render(debug: bool) -> str:
    """Return the rendered nginx.conf.

    Args:
        debug: what lookup('debug', 'sys-svc-webserver-core') answers.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool

    def lookup(kind: str, *terms: str) -> object:
        if kind == "nginx" and len(terms) == 1:
            return (
                ["/etc/nginx/conf.d/http/"]
                if terms[0].endswith("http_includes")
                else f"/var/lib/nginx/{terms[0]}"
            )
        if kind == "debug" and terms == DEBUG_SWITCH:
            return debug
        raise AssertionError(f"unexpected lookup: {kind} {terms}")

    return env.get_template(TEMPLATE).render(
        IS_SWARM_MODE=False,
        IS_KUBERNETES_MODE=False,
        IS_CLUSTER_MODE=False,
        WEBSERVER_PROXY_WORKER_PROCESSES=1,
        WEBSERVER_PROXY_WORKER_CONNECTIONS=256,
        WEBSERVER_PROXY_WORKER_RLIMIT_NOFILE=512,
        WEBSERVER_PROXY_MAP_HASH_BUCKET_SIZE=256,
        WEBSERVER_PROXY_MAP_HASH_MAX_SIZE=4096,
        WEBSERVER_PROXY_LOG_FIELD_MAX_LENGTH=64,
        WEBSERVER_PROXY_TOKEN_ROUTES=token_routes(),
        lookup=lookup,
    )


def directives(rendered: str, name: str) -> list[str]:
    """Return the arguments of every ``name`` directive, joined across lines.

    Args:
        rendered: the rendered nginx.conf.
        name: the directive, e.g. ``log_format``.
    """
    return re.findall(rf"^\s*{name}\s+([^;]*);", rendered, re.MULTILINE)


def log_formats(rendered: str) -> dict[str, str]:
    """Return every declared log format body by its name.

    Args:
        rendered: the rendered nginx.conf.
    """
    return {
        body.split(maxsplit=1)[0]: body.split(maxsplit=1)[1]
        for body in directives(rendered, "log_format")
    }


def nginx_variable(name: str, request_uri: str) -> str:
    """Return the value nginx gives a request variable for this request.

    Args:
        name: the variable name without ``$``, ``uri`` or ``request_uri``.
        request_uri: the request URI as the client sent it.
    """
    if name == "request_uri":
        return request_uri
    if name == "uri":
        return re.sub(r"/{2,}", "/", unquote(request_uri.split("?", 1)[0]))
    raise AssertionError(f"no nginx semantics modelled for ${name}")


def logged_path(rendered: str, request_uri: str) -> str:
    """Return the path the access log writes, resolved as nginx's map does.

    Args:
        rendered: the rendered nginx.conf.
        request_uri: the request URI as the client sent it.
    """
    source = re.search(r"map \$(\w+) \$infinito_access_log_path \{", rendered)
    if source is None:
        raise AssertionError("nginx.conf declares no map for $infinito_access_log_path")
    return mapped(
        rendered,
        "infinito_access_log_path",
        nginx_variable(source.group(1), request_uri),
    )


class TestAccessLogFormat(unittest.TestCase):
    def test_every_mode_writes_its_access_log_in_a_format_declared_here(self):
        for mode, debug in MODES.items():
            with self.subTest(mode=mode):
                rendered = render(debug)
                logs = [args.split() for args in directives(rendered, "access_log")]
                self.assertTrue(logs)
                for log in logs:
                    self.assertEqual(len(log), 2, log)
                    self.assertIn(log[1], log_formats(rendered))

    def test_no_format_logs_a_value_that_carries_secrets_or_has_no_limit(self):
        for mode, debug in MODES.items():
            for name, body in log_formats(render(debug)).items():
                with self.subTest(mode=mode, format=name):
                    self.assertIsNone(LEAKING_VARIABLE.search(body), body)

    def test_every_format_logs_method_redacted_path_and_status(self):
        for mode, debug in MODES.items():
            for name, body in log_formats(render(debug)).items():
                with self.subTest(mode=mode, format=name):
                    self.assertIn(f'"{METHOD} {REDACTED_PATH} {PROTOCOL}"', body)
                    self.assertIn("$status", body)

    def test_the_debug_format_keeps_host_timings_and_upstream(self):
        body = log_formats(render(True))["debug"]
        for variable in ("$host", "$request_time", "$upstream_response_time"):
            with self.subTest(variable=variable):
                self.assertIn(variable, body)


class TestLoggedPath(unittest.TestCase):
    rendered: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.rendered = render(False)

    def test_the_query_string_is_dropped(self):
        for request_uri, expected in (
            ("/", "/"),
            ("/index.php?access_token=s3cr3t", "/index.php"),
            ("/api/v1/items?page=2&token=s3cr3t", "/api/v1/items"),
            (
                "/realms/x/login-actions/action-token?key=s3cr3t",
                "/realms/x/login-actions/action-token",
            ),
        ):
            with self.subTest(request_uri=request_uri):
                self.assertEqual(logged_path(self.rendered, request_uri), expected)

    def test_token_routes_are_redacted(self):
        for request_uri, expected in (
            ("/password/reset/s3cr3t?email=a%40b.c", "/password/reset/[redacted]"),
            ("/i/confirm-email/s3cr3t/s3cr3t2", "/i/confirm-email/[redacted]"),
            ("/accounts/confirm-email/s3cr3t/", "/accounts/confirm-email/[redacted]"),
            (
                "/index.php/lostpassword/reset/form/s3cr3t/alice",
                "/index.php/lostpassword/reset/form/[redacted]",
            ),
            ("/u/password-reset/s3cr3t", "/u/password-reset/[redacted]"),
            ("/reset-password/s3cr3t", "/reset-password/[redacted]"),
            ("/session/email-login/s3cr3t", "/session/email-login/[redacted]"),
            ("/u/activate-account/s3cr3t", "/u/activate-account/[redacted]"),
            ("/auth/invite/a/s3cr3t", "/auth/invite/a/[redacted]"),
            ("/auth/pci/12/s3cr3t", "/auth/pci/[redacted]"),
            ("/Password/Reset/s3cr3t", "/Password/Reset/[redacted]"),
            ("/%70assword/reset/s3cr3t", "/password/reset/[redacted]"),
            ("/password%2Freset/s3cr3t?token=s3cr3t", "/password/reset/[redacted]"),
            ("//password//reset/s3cr3t", "/password/reset/[redacted]"),
        ):
            with self.subTest(request_uri=request_uri):
                logged = logged_path(self.rendered, request_uri)
                self.assertEqual(logged, expected)
                self.assertNotIn("s3cr3t", logged)

    def test_the_token_routes_of_our_applications_are_redacted(self):
        for route in (
            "/reset_password/",
            "/activate_account/",
            "/session/otp/",
            "/u/confirm-email-token/",
            "/u/confirm-old-email/",
            "/u/confirm-new-email/",
            "/u/confirm-admin/",
            "/u/confirm-bot-admin/",
            "/associate/",
            "/invites/",
            "/email/unsubscribe/",
            "/change-password/",
            "/change-email/",
            "/verify-email/",
            "/cancel-account/",
            "/invitation/",
            "/api/v1/invitations/",
            "/control/invite/",
            "/demo/fair/unlock/",
            "/demo/fair/order/AB3CD/",
            "/demo/fair/ticket/AB3CD/1/",
            "/api/v1/organizers/demo/events/fair/checkinlists/3/positions/",
            "/demo/fair/paypal2/pay/AB3CD/",
            "/demo/fair/stripe/sca/AB3CD/",
            "/control/settings/notifications/off/7/",
            "/index.php/s/",
            "/public.php/dav/files/",
            "/index.php/apps/files_sharing/publicpreview/",
        ):
            with self.subTest(route=route):
                self.assertEqual(
                    logged_path(self.rendered, f"{route}s3cr3t"), f"{route}[redacted]"
                )

    def test_lookalike_paths_are_logged_unchanged(self):
        for request_uri in (
            "/password/reset",
            "/xpassword/reset/abc",
            "/settings/password",
            "/confirm-email",
            "/remote.php/dav/files/alice/notes.txt",
            "/demo/fair/order/AB3CD",
            "/js/app.js",
        ):
            with self.subTest(request_uri=request_uri):
                self.assertEqual(logged_path(self.rendered, request_uri), request_uri)

    def test_a_long_path_is_cut_and_its_token_is_not_logged(self):
        for request_uri, expected in (
            ("/" + "a" * 70, "/" + "a" * 63),
            ("/" + "a" * 70 + "/password/reset/s3cr3t", "/" + "a" * 63),
            ("/a/password/reset/" + "s3cr3t" * 20, "/a/password/reset/[redacted]"),
        ):
            with self.subTest(request_uri=request_uri):
                self.assertEqual(logged_path(self.rendered, request_uri), expected)

    def test_both_modes_share_the_same_map(self):
        self.assertEqual(
            logged_path(render(True), "/password/reset/s3cr3t?x=1"),
            logged_path(self.rendered, "/password/reset/s3cr3t?x=1"),
        )


if __name__ == "__main__":
    unittest.main()
