# covers: cli/meta/ci/upgrade/parity/allow.yml group_vars/all/08_networks.yml
import io
import ipaddress
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cli.meta.ci.upgrade.parity import allow, diffs, scheme
from cli.meta.ci.upgrade.parity.__main__ import main

RELEASE_PASS = (
    "=== matrix-deploy: round 1/1 inv=/x variants={} apps=['a'] PASS 1 (sync) ==="
)
COMMIT_PASS = (
    "=== matrix-deploy: round 1/1 inv=/x variants={} apps=['a'] PASS 1 (sync) ==="
)
ASYNC_PASS = (
    "=== matrix-deploy: round 1/1 inv=/x variants={} apps=['a'] PASS 2 (async) ==="
)

COMPOSE_DIFF = [
    "TASK [sys-svc-compose : 📁 Create (optional) '/opt/compose/matomo/compose.yml'] ***",
    "--- before: /opt/compose/matomo/compose.yml",
    "+++ after: /root/.ansible/tmp/compose.yml.j2",
    "@@ -40,3 +40,3 @@",
    "       config:",
    "-        - subnet: 192.168.31.0/24",
    "+        - subnet: 10.192.31.0/24",
    "",
    "changed: [localhost]",
]


def _log(directory: str, lines: list[str]) -> str:
    path = Path(directory) / "deploy.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def _write(directory: str, name: str, text: str) -> str:
    path = Path(directory) / name
    path.write_text(text, encoding="utf-8")
    return str(path)


class TestLastSyncPass(unittest.TestCase):
    def test_the_last_sync_pass_is_this_commits_deploy(self):
        lines = [RELEASE_PASS, "release", COMMIT_PASS, "commit", ASYNC_PASS, "rotated"]
        self.assertEqual(
            [text for _number, text in diffs.last_sync_pass(lines)],
            [COMMIT_PASS, "commit"],
        )

    def test_line_numbers_count_from_one(self):
        self.assertEqual(diffs.last_sync_pass([COMMIT_PASS])[0][0], 1)

    def test_a_log_without_a_sync_pass_yields_nothing(self):
        self.assertEqual(diffs.last_sync_pass(["no deploy here"]), [])

    def test_runner_timestamps_and_colours_are_stripped(self):
        self.assertEqual(
            diffs.clean("2026-12-09T00:44:59.6756552Z \x1b[0;31m-old\x1b[0m\r\n"),
            "-old",
        )


class TestReadChanges(unittest.TestCase):
    def _changes(self, body: list[str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            return diffs.read_changes(_log(tmp, [RELEASE_PASS, *body]))

    def test_a_template_diff_records_its_changed_lines_only(self):
        change = self._changes(COMPOSE_DIFF)["/opt/compose/matomo/compose.yml"]
        self.assertEqual(list(change.removed), ["        - subnet: 192.168.31.0/24"])
        self.assertEqual(list(change.added), ["        - subnet: 10.192.31.0/24"])

    def test_a_line_edit_counts_as_the_files_content(self):
        changes = self._changes(
            [
                "--- before: /etc/a.conf (content)",
                "+++ after: /etc/a.conf (content)",
                "+x=1",
            ]
        )
        self.assertEqual(list(changes["/etc/a.conf"].added), ["x=1"])

    def test_a_state_diff_without_a_path_is_skipped(self):
        changes = self._changes(
            [
                "--- before",
                "+++ after",
                '-    "state": "absent"',
                '+    "state": "directory"',
            ]
        )
        self.assertEqual(changes, {})

    def test_a_file_attribute_diff_is_skipped(self):
        changes = self._changes(
            ["--- before: /etc/a.conf (file attributes)", '-    "mode": "0644"']
        )
        self.assertEqual(changes, {})

    def test_output_after_the_diff_does_not_count_as_a_change(self):
        changes = self._changes([*COMPOSE_DIFF, "+ echo traced by set -x"])
        self.assertEqual(len(changes["/opt/compose/matomo/compose.yml"].added), 1)

    def test_a_missing_final_newline_marker_is_skipped(self):
        changes = self._changes(
            ["--- before: /etc/a", "-x", "\\ No newline at end of file", "+x"]
        )
        self.assertEqual(changes["/etc/a"].remaining(), [("-", "x", 3), ("+", "x", 5)])

    def test_a_log_without_a_sync_pass_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(diffs.read_changes(_log(tmp, COMPOSE_DIFF)))


class TestFileChangeCancel(unittest.TestCase):
    def _change(self, lines: list[tuple[str, str]]) -> diffs.FileChange:
        change = diffs.FileChange()
        for number, (sign, text) in enumerate(lines, 1):
            change.record(sign, text, number)
        return change

    def test_a_reordered_file_cancels_out(self):
        change = self._change([("-", "a"), ("-", "b"), ("+", "b"), ("+", "a")])
        change.cancel()
        self.assertEqual(change.remaining(), [])

    def test_a_file_restored_by_a_later_task_cancels_out(self):
        change = self._change([("-", "snippet"), ("+", "snippet")])
        change.cancel()
        self.assertEqual(change.remaining(), [])

    def test_two_edits_leave_the_net_change(self):
        change = self._change([("-", "a"), ("+", "b"), ("-", "b"), ("+", "c")])
        change.cancel()
        self.assertEqual(change.remaining(), [("-", "a", 1), ("+", "c", 4)])

    def test_a_duplicate_line_cancels_once(self):
        change = self._change([("-", "x"), ("-", "x"), ("+", "x")])
        change.cancel()
        self.assertEqual(change.remaining(), [("-", "x", 2)])

    def test_a_translation_cancels_the_moved_line(self):
        change = self._change([("-", "ip 1"), ("+", "ip 2")])
        change.cancel(lambda text: text.replace("1", "2"))
        self.assertEqual(change.remaining(), [])


MOVE = (
    ipaddress.IPv4Network("192.168.31.0/24"),
    ipaddress.IPv4Network("10.192.31.0/24"),
)
POOL = ipaddress.IPv4Network("10.192.0.0/12")


class TestTranslate(unittest.TestCase):
    def test_a_host_keeps_its_offset(self):
        self.assertEqual(
            scheme.translate("ipv4_address: 192.168.31.7", [MOVE]),
            "ipv4_address: 10.192.31.7",
        )

    def test_a_subnet_becomes_the_new_subnet(self):
        self.assertEqual(
            scheme.translate("- subnet: 192.168.31.0/24", [MOVE]),
            "- subnet: 10.192.31.0/24",
        )

    def test_an_address_outside_every_moved_network_stays(self):
        self.assertEqual(
            scheme.translate("dns 192.168.32.1", [MOVE]), "dns 192.168.32.1"
        )

    def test_a_dotted_version_is_no_address(self):
        self.assertEqual(scheme.translate("v192.168.31.4.1", [MOVE]), "v192.168.31.4.1")

    def test_a_wider_prefix_keeps_its_length(self):
        self.assertEqual(
            scheme.translate("allow 192.168.31.0/16", [MOVE]), "allow 10.192.31.0/16"
        )

    def test_the_address_regex_of_a_moved_subnet_becomes_the_new_ones(self):
        self.assertEqual(
            scheme.translate(r"match-address:192\.168\.31\.\d+", [MOVE]),
            r"match-address:10\.192\.31\.\d+",
        )

    def test_the_address_regex_of_another_subnet_stays(self):
        self.assertEqual(
            scheme.translate(r"match-address:192\.168\.3\.\d+", [MOVE]),
            r"match-address:192\.168\.3\.\d+",
        )


STACK_RELEASE = """services:
  matomo:
    image: registry:5000/matomo:6.0.0
    deploy:
      resources:
        limits:
          cpus: '1.0'
    networks:
      openresty: {}
      default: null
"""
STACK_COMMIT = """services:

  matomo:
    image: "registry:5000/matomo:6.0.0"
    deploy:
      resources:
        limits:
          cpus: "1.0"
    networks:
      openresty:
        {}
      default:
"""


class TestStackFiles(unittest.TestCase):
    def _tree(self, root: str, node: str, text: str) -> None:
        stack = Path(root) / node / "opt/compose/matomo"
        stack.mkdir(parents=True)
        (stack / "compose.yml").write_text(text, encoding="utf-8")

    def _compare(self, release: str, commit: str) -> dict:
        logged = diffs.FileChange()
        logged.record("-", "    - default: null", 1)
        logged.record("+", "    - default:", 2)
        other = diffs.FileChange()
        other.record("+", "TOKEN=1", 3)
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(f"{tmp}/before", "mgr", release)
            self._tree(f"{tmp}/after", "mgr", commit)
            (Path(tmp) / "before/wrk").mkdir()
            return diffs.with_stack_files(
                {
                    "/opt/compose/matomo/compose.yml": logged,
                    "/opt/compose/m/.env/b.env": other,
                },
                Path(tmp) / "before",
                Path(tmp) / "after",
            )

    def test_a_stack_file_that_only_swarm_rewrote_drops_out(self):
        changes = self._compare(STACK_RELEASE, STACK_COMMIT)
        self.assertEqual(list(changes), ["/opt/compose/m/.env/b.env"])

    def test_a_real_stack_change_is_kept_by_its_dumped_lines(self):
        changes = self._compare(
            STACK_RELEASE, STACK_COMMIT.replace("matomo:6.0.0", "matomo:6.0.1")
        )
        stack = changes["/opt/compose/matomo/compose.yml"]
        self.assertEqual(
            [(sign, text.strip()) for sign, text, _n in stack.remaining()],
            [
                ("-", "image: registry:5000/matomo:6.0.0"),
                ("+", "image: registry:5000/matomo:6.0.1"),
            ],
        )
        self.assertEqual(stack.where, "lines of the dumped stack file")

    def test_a_file_without_both_snapshots_keeps_its_logged_change(self):
        changes = self._compare(STACK_RELEASE, STACK_COMMIT)
        self.assertEqual(changes["/opt/compose/m/.env/b.env"].where, "log lines")


class TestMoves(unittest.TestCase):
    def test_networks_on_a_new_subnet_move(self):
        before = {"matomo": MOVE[0], "bridge": ipaddress.IPv4Network("10.208.0.0/24")}
        after = {"matomo": MOVE[1], "bridge": ipaddress.IPv4Network("10.208.0.0/24")}
        self.assertEqual(scheme.moves(before, after), [MOVE])

    def test_the_listing_keeps_the_first_ipv4_subnet(self):
        with tempfile.TemporaryDirectory() as tmp:
            listing = _write(tmp, "n", "matomo fd00::/64 192.168.31.0/24 \nhost \n")
            self.assertEqual(scheme.read_networks(listing), {"matomo": MOVE[0]})

    def test_a_rendered_subnet_swap_is_a_move(self):
        change = diffs.FileChange()
        change.record("-", "        - subnet: 192.168.31.0/24", 1)
        change.record("+", "        - subnet: 10.192.31.0/24", 2)
        self.assertEqual(scheme.declared_moves({"compose.yml": change}), [MOVE])

    def test_an_uneven_subnet_swap_pairs_nothing(self):
        change = diffs.FileChange()
        change.record("-", "  - subnet: 192.168.31.0/24", 1)
        change.record("-", "  - subnet: 192.168.32.0/24", 2)
        change.record("+", "  - subnet: 10.192.31.0/24", 3)
        self.assertEqual(scheme.declared_moves({"compose.yml": change}), [])

    def test_only_moves_into_the_pool_at_the_same_length_count(self):
        outside = (MOVE[0], ipaddress.IPv4Network("172.16.31.0/24"))
        resized = (MOVE[0], ipaddress.IPv4Network("10.192.31.0/25"))
        self.assertEqual(scheme.into_pool([MOVE, MOVE, outside, resized], POOL), [MOVE])


class TestAllow(unittest.TestCase):
    def _read(self, text: str) -> list:
        with tempfile.TemporaryDirectory() as tmp:
            return allow.read_allowances(_write(tmp, "allow.yml", text))

    def test_the_shipped_allowlist_loads(self):
        shipped = Path(allow.__file__).with_name("allow.yml")
        self.assertTrue(allow.read_allowances(shipped))

    def test_the_shipped_coturn_denylist_is_allowed_only_where_and_as_added(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        coturn = "/opt/compose/coturn/compose.yml"
        line = "      --denied-peer-ip=10.0.0.0/8"
        self.assertEqual(
            allow.allowance_for(coturn, "+", line, shipped).kind, "security"
        )
        self.assertIsNone(allow.allowance_for(coturn, "-", line, shipped))
        self.assertIsNone(
            allow.allowance_for("/opt/compose/matomo/compose.yml", "+", line, shipped)
        )

    def test_the_shipped_mcp_64_key_is_allowed_only_where_and_as_changed(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        mcp = "/etc/nginx/conf.d/global/mcp-web-app-nextcloud.conf"
        removed = [
            "limit_req_zone  $binary_remote_addr zone=mcp_web_app_nextcloud_req:10m rate=4r/s;",
            "limit_conn_zone $binary_remote_addr zone=mcp_web_app_nextcloud_conn:10m;",
        ]
        added = [
            "map $binary_remote_addr $mcp_web_app_nextcloud_key {",
            '  "~^(?s)(.{8}).{8}$" $1;',
            "  default $binary_remote_addr;",
            "}",
            "limit_req_zone  $mcp_web_app_nextcloud_key zone=mcp_web_app_nextcloud_req:10m rate=4r/s;",
            "limit_conn_zone $mcp_web_app_nextcloud_key zone=mcp_web_app_nextcloud_conn:10m;",
        ]
        for line in removed:
            self.assertEqual(
                allow.allowance_for(mcp, "-", line, shipped).kind, "security"
            )
            self.assertIsNone(allow.allowance_for(mcp, "+", line, shipped))
        for line in added:
            self.assertEqual(
                allow.allowance_for(mcp, "+", line, shipped).kind, "security"
            )
            self.assertIsNone(allow.allowance_for(mcp, "-", line, shipped))
            self.assertIsNone(
                allow.allowance_for(
                    "/etc/nginx/conf.d/global/other.conf", "+", line, shipped
                )
            )

    def test_the_shipped_bind_moves_are_allowed_only_with_the_hardcoded_address(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        env = "/opt/compose/api/.env/env"
        compose = "/opt/compose/fider/compose.yml"
        for path, line in (
            (env, "API_HOST=0.0.0.0"),
            (env, "BRIDGY_BIND=0.0.0.0:8080"),
            (compose, '      ADAPTER_HOST: "0.0.0.0"'),
        ):
            self.assertEqual(allow.allowance_for(path, "+", line, shipped).kind, "bind")
            self.assertIsNone(allow.allowance_for(path, "-", line, shipped))
        for path, line in (
            (env, "API_HOST=::"),
            (env, "API_HOST="),
            (env, "BRIDGY_BIND=[::]:8080"),
            (compose, '      ADAPTER_HOST: "::"'),
        ):
            self.assertIsNone(allow.allowance_for(path, "+", line, shipped))

    def test_the_shipped_unspecified_range_guards_are_security(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        moodle = "/opt/compose/moodle/.env/env"
        self.assertEqual(
            allow.allowance_for(
                moodle, "-", "MOODLE_EGRESS_BLOCKED_HOSTS=127.0.0.0/8,0.0.0.0", shipped
            ).kind,
            "security",
        )
        self.assertEqual(
            allow.allowance_for(
                moodle,
                "+",
                "MOODLE_EGRESS_BLOCKED_HOSTS=127.0.0.0/8,0.0.0.0/8",
                shipped,
            ).kind,
            "security",
        )
        self.assertIsNone(
            allow.allowance_for(
                moodle, "+", "MOODLE_EGRESS_BLOCKED_HOSTS=127.0.0.0/8", shipped
            )
        )

    def test_the_shipped_tor_smtp_bind_is_allowed_only_with_the_hardcoded_address(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        env = "/opt/compose/tor-smtp/.env/env"
        gateway = "/opt/compose/tor-smtp/tor_smtp_gateway.py"
        self.assertEqual(
            allow.allowance_for(env, "+", "TOR_SMTP_LISTEN_HOST=0.0.0.0", shipped).kind,
            "bind",
        )
        self.assertIsNone(
            allow.allowance_for(env, "+", "TOR_SMTP_LISTEN_HOST=::", shipped)
        )
        self.assertEqual(
            allow.allowance_for(
                gateway,
                "+",
                'LISTEN_HOST = os.environ["TOR_SMTP_LISTEN_HOST"]',
                shipped,
            ).kind,
            "bind",
        )
        self.assertIsNone(
            allow.allowance_for(gateway, "+", 'LISTEN_HOST = "::"', shipped)
        )

    def test_the_shipped_swarm_stamps_are_redeploys(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        probe = "/run/svc-storage-nfs-client/probe/.svc-storage-nfs-client-probe.mgr"
        self.assertEqual(
            allow.allowance_for(
                probe, "+", "probed-at=2026-12-19T11:53:35Z", shipped
            ).kind,
            "redeploy",
        )
        self.assertIsNone(allow.allowance_for(probe, "+", "probed-by=wrk", shipped))
        label = "      infinito.image-id: sha256:" + "a" * 64
        self.assertEqual(
            allow.allowance_for(
                "/opt/compose/matomo/compose.yml", "-", label, shipped
            ).kind,
            "redeploy",
        )

    def test_the_shipped_swarm_content_hashes_are_redeploys(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        compose = "/opt/compose/stalwart/compose.yml"
        for line in (
            "      infinito.sso-proxy.config-sha256: " + "0" * 64,
            "    name: stalwart_config_file_d9e39053",
        ):
            for sign in "-+":
                with self.subTest(sign=sign, line=line):
                    self.assertEqual(
                        allow.allowance_for(compose, sign, line, shipped).kind,
                        "redeploy",
                    )
        for line in (
            "    name: stalwart",
            "    name: stalwart_data",
            "    name: stalwart_config_file_d9e3905",
        ):
            with self.subTest(line=line):
                self.assertIsNone(allow.allowance_for(compose, "+", line, shipped))

    def test_the_shipped_dashboard_env_file_is_a_bind_only_where_added(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        dashboard = "/opt/compose/dashboard/compose.yml"
        for line in ("    env_file:", "    - /opt/compose/dashboard/.env/env"):
            with self.subTest(line=line):
                self.assertEqual(
                    allow.allowance_for(dashboard, "+", line, shipped).kind, "bind"
                )
                self.assertIsNone(allow.allowance_for(dashboard, "-", line, shipped))
                self.assertIsNone(
                    allow.allowance_for(
                        "/opt/compose/matomo/compose.yml", "+", line, shipped
                    )
                )

    def test_the_shipped_tor_smtp_docstring_may_count_six_rendered_keys(self):
        shipped = allow.read_allowances(Path(allow.__file__).with_name("allow.yml"))
        gateway = "/opt/compose/tor-smtp/tor_smtp_gateway.py"
        for sign, line in (
            (
                "-",
                "Environment (compose supplies the first five from the role config; the last two",
            ),
            (
                "+",
                "Environment (compose supplies the first six from the role config; the last",
            ),
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    allow.allowance_for(gateway, sign, line, shipped).kind, "bind"
                )

    def test_a_mapping_root_is_refused(self):
        with self.assertRaises(TypeError):
            self._read("kind: redeploy\n")

    def test_an_entry_without_a_reason_is_refused(self):
        with self.assertRaises(ValueError):
            self._read("- {kind: redeploy, path: /a, line: x}\n")

    def test_an_unknown_kind_is_refused(self):
        with self.assertRaises(ValueError):
            self._read("- {kind: cosmetic, path: /a, line: x, reason: r}\n")

    def test_the_line_regex_sees_the_sign(self):
        allowances = self._read(
            "- {kind: redeploy, path: /opt/compose/*/.env/*, line: '^\\+TOKEN=', reason: r}\n"
        )
        self.assertIsNotNone(
            allow.allowance_for("/opt/compose/m/.env/b.env", "+", "TOKEN=1", allowances)
        )
        self.assertIsNone(
            allow.allowance_for("/opt/compose/m/.env/b.env", "-", "TOKEN=1", allowances)
        )
        self.assertIsNone(allow.allowance_for("/etc/b.env", "+", "TOKEN=1", allowances))


class TestMain(unittest.TestCase):
    def _run(self, body: list[str]) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            networks = _write(tmp, "networks", "bridge 10.208.0.0/24 \n")
            allowances = _write(
                tmp,
                "allow.yml",
                "- {kind: redeploy, path: /opt/compose/m/.env/b.env, line: '^\\+TOKEN=', reason: r}\n",
            )
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = main(
                    [
                        "--log",
                        _log(tmp, body),
                        "--networks-before",
                        networks,
                        "--networks-after",
                        networks,
                        "--allow",
                        allowances,
                    ]
                )
            return rc, out.getvalue() + err.getvalue()

    def test_the_address_scheme_alone_passes(self):
        rc, out = self._run([RELEASE_PASS, *COMPOSE_DIFF])
        self.assertEqual(rc, 0, out)
        self.assertIn("subnet moved: 192.168.31.0/24 -> 10.192.31.0/24", out)
        self.assertIn("2 address scheme", out)

    def test_an_allowlisted_line_passes(self):
        rc, out = self._run(
            [RELEASE_PASS, "--- before: /opt/compose/m/.env/b.env", "+TOKEN=abc"]
        )
        self.assertEqual(rc, 0, out)
        self.assertIn("1 redeploy", out)

    def test_an_unexplained_line_fails_without_printing_it(self):
        rc, out = self._run(
            [
                RELEASE_PASS,
                "--- before: /opt/compose/m/.env/db.env",
                "-PASSWORD=old-s3cret",
                "+PASSWORD=new-s3cret",
            ]
        )
        self.assertEqual(rc, 1)
        self.assertIn("/opt/compose/m/.env/db.env", out)
        self.assertNotIn("s3cret", out)

    def test_a_log_without_a_sync_pass_fails(self):
        rc, out = self._run(COMPOSE_DIFF)
        self.assertEqual(rc, 1)
        self.assertIn("holds no sync pass", out)

    def test_one_stack_snapshot_alone_is_refused(self):
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            main(
                [
                    "--log",
                    "l",
                    "--networks-before",
                    "n",
                    "--networks-after",
                    "n",
                    "--allow",
                    "a",
                    "--stacks-before",
                    "s",
                ]
            )


if __name__ == "__main__":
    unittest.main()
