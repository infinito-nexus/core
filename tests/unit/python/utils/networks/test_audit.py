# covers: roles/**
import tempfile
import unittest
from pathlib import Path

from utils.networks import audit
from utils.networks.audit import (
    LISTEN_WITHOUT_IPV4,
    LISTEN_WITHOUT_IPV6,
    NO_SURFACE,
    UNDECLARED,
    audit_role,
    has_network_surface,
    listen_pair_findings,
    schema_errors,
    text_findings,
)
from utils.roles import lifecycle
from utils.roles.mapping import (
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_PLAYWRIGHT_SPEC,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

_ISSUE = "https://git.example.org/upstream/project/issues/12"
_PR = "https://git.example.org/upstream/project/pull/13"
_CORE_ISSUE = "https://github.com/infinito-nexus/core/issues/14"


class TestSchemaErrors(unittest.TestCase):
    def test_every_state_is_valid_on_its_own_except_unsupported(self):
        self.assertEqual(schema_errors({"state": "pending"}), [])
        self.assertEqual(schema_errors({"state": "verified"}), [])

    def test_a_missing_block_is_refused(self):
        self.assertEqual(schema_errors(None), ["ipv6.state is missing"])

    def test_a_block_without_state_is_refused(self):
        self.assertEqual(schema_errors({}), ["ipv6.state is missing"])

    def test_an_unknown_state_is_refused(self):
        self.assertEqual(
            schema_errors({"state": "partial"}),
            ["ipv6.state 'partial' is not one of pending, verified, unsupported"],
        )

    def test_an_unknown_key_is_refused(self):
        self.assertEqual(
            schema_errors({"state": "pending", "note": "x"}),
            ["ipv6.note is not a known key"],
        )

    def test_unsupported_needs_the_upstream_issue(self):
        self.assertEqual(
            schema_errors({"state": "unsupported", "pr": _PR}),
            ["ipv6.issue is required for unsupported"],
        )

    def test_unsupported_takes_the_upstream_pull_request_where_one_exists(self):
        self.assertEqual(schema_errors({"state": "unsupported", "issue": _ISSUE}), [])
        self.assertEqual(
            schema_errors({"state": "unsupported", "issue": _ISSUE, "pr": _PR}), []
        )

    def test_unsupported_takes_gitlab_and_gitea_links(self):
        self.assertEqual(
            schema_errors(
                {
                    "state": "unsupported",
                    "issue": "https://gitlab.example.org/group/project/-/issues/5",
                    "pr": "https://gitea.example.org/owner/project/pulls/6",
                }
            ),
            [],
        )
        self.assertEqual(
            schema_errors(
                {
                    "state": "unsupported",
                    "issue": _ISSUE,
                    "pr": "https://gitlab.example.org/group/project/-/merge_requests/7",
                }
            ),
            [],
        )

    def test_swapped_issue_and_pull_request_are_refused(self):
        self.assertEqual(
            schema_errors({"state": "unsupported", "issue": _PR, "pr": _ISSUE}),
            [
                f"ipv6.issue {_PR!r} is not an upstream issue URL",
                f"ipv6.pr {_ISSUE!r} is not an upstream pull request URL",
            ],
        )

    def test_a_workaround_must_be_a_core_issue(self):
        self.assertEqual(
            schema_errors({"state": "verified", "workaround": [_CORE_ISSUE]}), []
        )
        self.assertEqual(
            schema_errors({"state": "verified", "workaround": [_ISSUE]}),
            [f"ipv6.workaround {_ISSUE!r} is not an infinito-nexus/core issue URL"],
        )

    def test_a_core_pull_request_is_no_workaround_issue(self):
        pull = "https://github.com/infinito-nexus/core/pull/14"
        self.assertEqual(
            schema_errors({"state": "verified", "workaround": [pull]}),
            [f"ipv6.workaround {pull!r} is not an infinito-nexus/core issue URL"],
        )

    def test_a_bare_workaround_string_is_refused(self):
        self.assertEqual(
            schema_errors({"state": "verified", "workaround": _CORE_ISSUE}),
            ["ipv6.workaround must be a non-empty list of issue URLs"],
        )


class TestTextFindings(unittest.TestCase):
    def test_an_ipv4_wildcard_bind_is_a_finding(self):
        self.assertEqual(text_findings("http_addr = 0.0.0.0\n"), [(1, "0.0.0.0 bind")])

    def test_an_ipv4_wildcard_range_is_no_bind(self):
        self.assertEqual(
            text_findings("--denied-peer-ip=0.0.0.0-0.255.255.255 0.0.0.0/0"), []
        )

    def test_a_loopback_listen_is_a_finding(self):
        self.assertEqual(
            text_findings("listen-address=127.0.0.1\n"), [(1, "127.0.0.1 bind")]
        )

    def test_a_literal_ipv6_wildcard_bind_is_a_finding(self):
        for line in (
            'bind_address: "::"',
            "--listen=:: --port 80",
        ):
            with self.subTest(line=line):
                self.assertEqual(text_findings(line), [(1, ":: bind")])

    def test_a_literal_next_to_the_lookup_is_still_a_finding(self):
        self.assertEqual(
            text_findings(
                "listen: \"[::]:22\" {{ lookup('bind_any', application_id, all_families='*') }}"
            ),
            [(1, ":: bind")],
        )

    def test_a_lone_nginx_ipv6_listen_also_lacks_its_ipv4_twin(self):
        self.assertEqual(
            text_findings("listen [::]:8080;"),
            [(1, ":: bind"), (1, LISTEN_WITHOUT_IPV4)],
        )

    def test_a_bind_from_the_lookup_or_to_a_host_is_no_finding(self):
        for line in (
            "address = \"{{ lookup('bind_any', application_id, 8200) }}\"",
            "server.host: {{ lookup('bind_any', application_id, all_families=\"'::'\") }}",
            "bind_address: ::1",
            "listen fd00::1:8080;",
            "listen_url: http://[::1]:8080",
            "allow ::ffff:0:0/96;",
        ):
            with self.subTest(line=line):
                self.assertEqual(text_findings(line), [])

    def test_a_loopback_client_url_is_no_bind(self):
        self.assertEqual(
            text_findings('test: ["CMD", "curl", "http://127.0.0.1:8080/health"]'),
            [],
        )
        self.assertEqual(text_findings("listen_url: http://127.0.0.1:8080"), [])

    def test_a_resolver_without_ipv6_is_a_finding(self):
        self.assertEqual(
            text_findings("resolver 127.0.0.11 ipv6=off valid=30s;"),
            [(1, "ipv6=off resolver")],
        )

    def test_an_allowlist_of_ipv4_ranges_only_is_a_finding(self):
        self.assertEqual(
            text_findings("ALLOWED_PRIVATE_ADDRESSES: 10.192.200.0/24"),
            [(1, "IPv4-only allowlist")],
        )
        self.assertEqual(
            text_findings(
                "ALLOWED: \"{{ lookup('config', 'x', 'networks.local.subnet') }}\""
            ),
            [(1, "IPv4-only allowlist")],
        )

    def test_an_allowlist_with_an_ipv6_range_is_no_finding(self):
        self.assertEqual(text_findings("mynetworks = 127.0.0.0/8 [::1]/128"), [])


class TestListenPairFindings(unittest.TestCase):
    def test_a_bare_port_without_its_ipv6_twin_is_a_finding(self):
        self.assertEqual(
            listen_pair_findings(["server {", "    listen 80;", "}"]),
            [(2, LISTEN_WITHOUT_IPV6)],
        )

    def test_every_ipv4_wildcard_form_pairs_its_ipv6_twin(self):
        for ipv4 in ("listen 80;", "listen *:80;", "listen 0.0.0.0:80 default_server;"):
            with self.subTest(ipv4=ipv4):
                self.assertEqual(
                    listen_pair_findings([ipv4, "listen [::]:80 default_server;"]), []
                )

    def test_an_ipv6_listen_without_its_ipv4_twin_is_a_finding(self):
        self.assertEqual(
            listen_pair_findings(
                ["listen 80;", "listen [::]:443 ssl;", "listen [::]:80;"]
            ),
            [(2, LISTEN_WITHOUT_IPV4)],
        )

    def test_an_ipv6_listen_with_ipv6only_off_serves_both_families(self):
        self.assertEqual(listen_pair_findings(["listen [::]:80 ipv6only=off;"]), [])

    def test_udp_and_tcp_listens_pair_separately(self):
        self.assertEqual(
            listen_pair_findings(["listen 443 ssl;", "listen [::]:443 quic;"]),
            [(1, LISTEN_WITHOUT_IPV6), (2, LISTEN_WITHOUT_IPV4)],
        )

    def test_a_jinja_port_pairs_the_twin_of_the_same_expression(self):
        for ipv4, ipv6 in (
            ("listen {{ MOODLE_NGINX_PORT }};", "listen [::]:{{ MOODLE_NGINX_PORT }};"),
            (
                "listen {{ lookup('tls', domain, 'ports.web') }} ssl;",
                "listen [::]:{{  lookup('tls', domain, 'ports.web') }} ssl;",
            ),
        ):
            with self.subTest(ipv4=ipv4):
                self.assertEqual(listen_pair_findings([ipv4, ipv6]), [])

    def test_a_jinja_target_beside_bind_any_may_serve_both_families(self):
        loop = "{% for target in query('bind_any', application_id, 80) %}"
        self.assertEqual(listen_pair_findings([loop, "    listen {{ target }};"]), [])

    def test_a_lone_jinja_port_lacks_its_ipv6_twin(self):
        self.assertEqual(
            listen_pair_findings(["  listen {{ MAGENTO_NGINX_PORT }};"]),
            [(1, LISTEN_WITHOUT_IPV6)],
        )

    def test_a_lone_jinja_ipv6_twin_lacks_its_ipv4_listen(self):
        self.assertEqual(
            listen_pair_findings(["listen [::]:{{ PORT }};"]),
            [(1, LISTEN_WITHOUT_IPV4)],
        )

    def test_other_listen_spellings_are_no_nginx_listen(self):
        self.assertEqual(
            listen_pair_findings(
                [
                    "  listen: restart",
                    "listen = 0.0.0.0:9000",
                    "listen-address=127.0.0.1",
                    "listen 127.0.0.1:8080;",
                    "listen unix:/run/app.sock;",
                    "listen fd00::1:8080;",
                ]
            ),
            [],
        )


class _RoleTree(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.role = root / "roles" / "web-app-demo"
        self.role.mkdir(parents=True)
        original = audit.PROJECT_ROOT
        audit.PROJECT_ROOT = root
        self.addCleanup(setattr, audit, "PROJECT_ROOT", original)

    def write(self, relative: str, text: str) -> None:
        path = self.role / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class TestNetworkSurface(_RoleTree):
    def test_a_role_without_network_code_has_no_surface(self):
        self.write(
            ROLE_FILE_TASKS_MAIN,
            "- name: Bind the desktop to the agents\n  listen: restart\n",
        )
        self.assertFalse(has_network_surface(self.role))
        self.assertEqual(audit_role(self.role).state, NO_SURFACE)

    def test_a_listen_directive_is_a_surface(self):
        self.write("templates/site.conf.j2", "listen 8080;\n")
        self.assertTrue(has_network_surface(self.role))
        self.assertEqual(audit_role(self.role).state, UNDECLARED)

    def test_an_address_literal_is_a_surface(self):
        self.write(ROLE_FILE_VARS_MAIN, "UPSTREAM: 10.0.0.5\n")
        self.assertTrue(has_network_surface(self.role))

    def test_a_bind_in_the_playwright_specs_is_no_surface(self):
        self.write(
            ROLE_FILE_PLAYWRIGHT_SPEC,
            "const real = navigator.geolocation.getCurrentPosition"
            ".bind(navigator.geolocation);\n",
        )
        self.write(
            str(Path(ROLE_FILE_PLAYWRIGHT_SPEC).parent / "test-phone.js"),
            "const query = navigator.permissions.query.bind(navigator.permissions);\n",
        )
        self.assertFalse(has_network_surface(self.role))
        self.assertEqual(audit_role(self.role).state, NO_SURFACE)

    def test_a_bind_in_files_outside_the_playwright_specs_is_a_surface(self):
        self.write("files/server.py", "sock.bind((HOST, PORT))\n")
        self.assertTrue(has_network_surface(self.role))
        self.assertEqual(audit_role(self.role).state, UNDECLARED)

    def test_a_javascript_bind_event_helper_or_svg_path_is_no_surface(self):
        for name in ("shared.js", "globe.mjs", "tool.cjs", "design.js.j2"):
            self.write(
                f"files/{name}",
                "function bind() {\n"
                "this.#listen();\n"
                "this.listen();\n"
                "const write = process.stdout.write.bind(process.stdout);\n"
                'const ICON = ["M8 7.2a.8.8 0 1 0 0 1.6.8.8 0 1 0 0-1.6Z"];\n',
            )
        self.assertFalse(has_network_surface(self.role))
        self.assertEqual(audit_role(self.role).state, NO_SURFACE)

    def test_a_javascript_server_or_address_is_a_surface(self):
        for index, line in enumerate(
            (
                "server.listen(8080);\n",
                "server.listen(\n  PORT,\n);\n",
                'const socket = require("dgram").createSocket("udp4");\n',
                'const HOST = "0.0.0.0";\n',
                'const API = "http://10.0.0.5:8080";\n',
            )
        ):
            with self.subTest(line=line):
                name = f"files/server-{index}.js"
                self.write(name, line)
                self.assertTrue(has_network_surface(self.role))
                self.assertEqual(audit_role(self.role).state, UNDECLARED)
                (self.role / name).unlink()


class TestAuditRole(_RoleTree):
    def test_a_declared_role_reports_its_state_and_findings(self):
        self.write(
            ROLE_FILE_META_NETWORKS, "local:\n  index: 3\nipv6:\n  state: verified\n"
        )
        self.write("templates/app.conf.j2", "bind 0.0.0.0\n")
        row = audit_role(self.role)
        self.assertEqual(row.state, "verified")
        self.assertEqual(row.schema, ())
        self.assertEqual(
            row.findings,
            ("roles/web-app-demo/templates/app.conf.j2:1: 0.0.0.0 bind",),
        )

    def test_a_declared_role_without_ipv6_block_is_undeclared(self):
        self.write(ROLE_FILE_META_NETWORKS, "local:\n  index: 3\n")
        row = audit_role(self.role)
        self.assertEqual(row.state, UNDECLARED)
        self.assertEqual(row.schema, ("ipv6.state is missing",))

    def test_a_retired_role_needs_no_block_and_reports_no_findings(self):
        stage = min(lifecycle.load().with_flag(lifecycle.RETIRED))
        self.write(ROLE_FILE_META_SERVICES, f"demo:\n  lifecycle: {stage}\n")
        self.write(ROLE_FILE_META_NETWORKS, "local:\n  index: 3\n")
        self.write("templates/app.conf.j2", "bind 0.0.0.0\n")
        row = audit_role(self.role)
        self.assertEqual(
            (row.state, row.findings, row.schema), (lifecycle.RETIRED, (), ())
        )


if __name__ == "__main__":
    unittest.main()
