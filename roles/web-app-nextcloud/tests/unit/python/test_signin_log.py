"""The access lines beside Nextcloud's sign-in log carry nothing a visitor can abuse."""

from __future__ import annotations

import importlib.util
import re
import unittest

from jinja2 import ChainableUndefined, Environment, select_autoescape

from tests.utils.templating import bind_any
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-nextcloud"
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
ATOMIC_PIPE_WRITE = 4096
SECRET = "s3cr3t"
VISITOR = "203.0.113.7"


def _lookup(kind: str, application_id: str, path: str) -> object:
    if kind != "config":
        return False
    node = {"services": SERVICES}
    for key in path.split("."):
        node = node[key]
    return node


def _render(source: str, **values: object) -> str:
    env = Environment(
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.globals["lookup"] = _lookup
    env.globals["query"] = lambda _name, *terms, **options: bind_any(False)(
        *terms, **options
    )
    env.filters["bool"] = bool
    return env.from_string(source).render(application_id="web-app-nextcloud", **values)


def _template(name: str) -> str:
    limit = "NEXTCLOUD_SIGNIN_LOG_FIELD_LIMIT"
    return _render(
        read_text(str(ROLE / "templates" / name)), **{limit: _render(VARS[limit])}
    )


def _nginx_escape(value: str) -> str:
    return re.sub(
        r'["\\\x00-\x1f\x7f-\xff]', lambda char: f"\\x{ord(char[0]):02X}", value
    )


def _nginx_line(request: dict[str, str]) -> str:
    """Return the access line of the inner nginx.

    Args:
        request: nginx variables of the request, one character per byte.
    """
    rendered = _template("docker.conf.j2")
    variables = {
        "remote_addr": "172.18.0.4",
        "time_local": "25/Dec/2026:14:39:03 +0000",
        "server_protocol": "HTTP/1.1",
        "status": "401",
        "body_bytes_sent": "500",
        "request": f"{request['request_method']} {request['request_uri']} HTTP/1.1",
        "http_referer": f"https://cloud.example.org/?x={SECRET}",
        "remote_user": SECRET,
        **request,
    }
    for source, target, pattern, group in re.findall(
        r'map \$(\w+) \$(nextcloud_log_\w+) \{\s*"~([^"]+)" \$(\w+);\s*\}', rendered
    ):
        match = re.search(pattern, variables[source])
        variables[target] = match[group] if match else ""
    parts = re.search(r"log_format\s+main\s+([^;]+);", rendered)[1]
    return re.sub(
        r"\$(\w+)",
        lambda name: _nginx_escape(variables[name[1]]),
        "".join(re.findall(r"'([^']*)'", parts)),
    )


def _fpm_line(user: str) -> str:
    """Return the access line of PHP-FPM.

    Args:
        user: user name of the Basic authentication.
    """
    access_format = re.search(
        r'^access\.format = "(.*)"$', _template("fpm-pool.conf.j2"), re.MULTILINE
    )[1].replace('\\"', '"')
    values = {
        "R": "172.18.0.5",
        "u": user,
        "t": "25/Dec/2026:14:39:03 +0000",
        "m": "PROPFIND",
        "r": "/remote.php",
        "q": f"token={SECRET}",
        "Q": "?",
        "s": "401",
    }
    return re.sub(r"%(\w)", lambda name: values[name[1]], access_format)


def _request(**variables: str) -> dict[str, str]:
    return {
        "request_method": "GET",
        "request_uri": "/login",
        "http_user_agent": "Mozilla/5.0 (Linux) mirall/3.14",
        "http_x_forwarded_for": VISITOR,
        **variables,
    }


class TestNginxAccessLine(unittest.TestCase):
    def test_a_token_in_the_url_the_referer_and_the_basic_user_stay_out(self):
        for uri, path in (
            (f"/login?user=erika&password={SECRET}", "/login"),
            (f"/s/{SECRET}/download", "/s"),
            (f"/index.php/s/{SECRET}", "/index.php/s"),
            (
                f"/index.php/lostpassword/reset/form/{SECRET}/x",
                "/index.php/lostpassword",
            ),
            (f"/login/v2/flow/{SECRET}", "/login"),
            (f"/public.php/dav/files/{SECRET}/", "/public.php"),
            (
                f"/ocs/v2.php/apps/spreed/api/v4/room/{SECRET}",
                "/ocs/v2.php/apps/spreed",
            ),
        ):
            with self.subTest(uri=uri):
                line = _nginx_line(_request(request_uri=uri))
                self.assertNotIn(SECRET, line)
                self.assertIn(f'"GET {path} HTTP/1.1" 401', line)

    def test_the_line_ends_with_the_address_the_front_proxy_added(self):
        for forwarded in (
            VISITOR,
            f"192.0.2.1, {VISITOR}",
            f'x" "192.0.2.1", {VISITOR}',
            "\xff" * 9000 + f", {VISITOR}",
        ):
            with self.subTest(forwarded=forwarded[:40]):
                line = _nginx_line(_request(http_x_forwarded_for=forwarded))
                self.assertTrue(line.endswith(f'" "{VISITOR}"'), line[-80:])

    def test_a_request_of_raw_bytes_stays_in_one_short_line(self):
        for name, filler in (("bytes 0xFF", "\xff"), ("quotes", '"'), ("letters", "a")):
            with self.subTest(filler=name):
                line = _nginx_line(
                    _request(
                        request_method="A" * 9000,
                        request_uri="/" + filler * 9000,
                        http_user_agent=filler * 9000,
                        http_x_forwarded_for=filler * 9000,
                    )
                )
                self.assertNotIn("\n", line)
                self.assertLessEqual(len(line) + 1, ATOMIC_PIPE_WRITE)


class TestFpmAccessLine(unittest.TestCase):
    def test_the_basic_user_and_the_query_stay_out(self):
        line = _fpm_line("erika")
        self.assertNotIn("erika", line)
        self.assertNotIn(SECRET, line)
        self.assertIn('"PROPFIND /remote.php" 401', line)


class TestAuditApp(unittest.TestCase):
    def test_the_deploy_enables_the_audit_app_the_image_ships_disabled(self):
        spec = importlib.util.spec_from_file_location(
            "nextcloud_plugin_plan", ROLE / "filter_plugins/nextcloud_plugin_plan.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        items = [
            {
                "key": "admin_audit",
                "value": load_yaml_any(str(ROLE / "meta/addons/admin_audit.yml")),
            }
        ]
        plan = module.nextcloud_plugin_plan(
            items, {"enabled": {}, "disabled": {"admin_audit": "1.24.0"}}
        )
        self.assertEqual(plan["enable"], ["admin_audit"])


if __name__ == "__main__":
    unittest.main()
