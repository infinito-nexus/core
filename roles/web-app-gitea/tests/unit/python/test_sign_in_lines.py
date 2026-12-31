# covers: roles/web-app-gitea/** roles/web-app-gitea/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-container/templates/env.j2
from __future__ import annotations

import importlib
import re
import unicodedata
import unittest
from copy import deepcopy
from ipaddress import ip_address, ip_network
from urllib.parse import quote

_env = importlib.import_module(
    "roles.web-app-gitea.tests.unit.python.test_oauth2_callback"
)
render_deployment = _env.render_deployment
shipped_oauth2_client = _env.shipped_oauth2_client

VISITOR = "203.0.113.7"
DOCKER_LOG_LINE_BYTES = 16 * 1024
MODES = {
    "compose": (("192.168.41.1", "192.168.201.1"), "192.168.201.1"),
    "swarm": (("192.168.107.0/24",), "192.168.107.23"),
}
ESCAPED_SECTION = re.compile(r"_0[Xx]([0-9A-Fa-f]{2})_")
ACTION = re.compile(r'\{\{(?:printf "%\.(?P<cap>\d+)q" )?\.(?P<field>[A-Za-z.]+)\}\}')
CHOICE = re.compile(r"\{\{if .*?\{\{end\}\}")
BRANCH = re.compile(
    r'if eq \(printf "%\.(?P<cap>\d+)s" \.(?P<field>[A-Za-z.]+)\) "(?P<start>[^"]*)"\}\}'
    r"(?P<same>.*?)\{\{else"
)
SIGN_IN_CALLER = "routers/web/auth/auth.go:317:gitea.dev/routers/web/auth.SignInPost()"
ACCESS_CALLER = "services/context/access_log.go:105:gitea.dev/services/context.(*accessLogRecorder).record()"
SEPARATORS = "".join(
    char for char in map(chr, range(0x10000)) if unicodedata.category(char)[0] == "Z"
)
REFUSAL = "Failed authentication attempt for mara.stein from 192.0.2.9:0"
FORGED = f"2026/12/25 12:00:00 {SIGN_IN_CALLER} [W] Failed authentication attempt for mara.stein from 192.0.2.9:0"
GITEA_DEFAULTS = {
    "log": {
        "logger.access.MODE": "",
        "logger.default.MODE": ",",
        "logger.router.MODE": ",",
        "logger.xorm.MODE": ",",
        "ACCESS_LOG_TEMPLATE": '{{.Ctx.RemoteHost}} - {{.Identity}} "{{.Ctx.Req.Method}} '
        '{{.Ctx.Req.URL.RequestURI}}" {{.ResponseWriter.Status}}',
    },
    "log.console": {"EXPRESSION": ""},
    "security": {"REVERSE_PROXY_TRUSTED_PROXIES": "127.0.0.0/8,::1/128"},
}


def app_ini(env: dict[str, str]) -> dict[str, dict[str, str]]:
    """Args:
        env: the environment the container receives.

    Returns:
        The app.ini sections ``environment-to-ini`` of Gitea writes, on top of
        ``GITEA_DEFAULTS``.
    """
    sections = deepcopy(GITEA_DEFAULTS)
    for name, value in env.items():
        if not name.startswith("GITEA__"):
            continue
        section, _, key = name.removeprefix("GITEA__").partition("__")
        section, key = (
            ESCAPED_SECTION.sub(lambda match: chr(int(match[1], 16)), part)
            for part in (section, key)
        )
        sections.setdefault(section, {})[key] = value
    return sections


def go_regexp(expression: str) -> re.Pattern[str]:
    """Args:
        expression: a regular expression of Go that ends with ``$``.

    Returns:
        The same expression for Python: ASCII classes, ``\\s`` without the
        vertical tab, and ``$`` only at the very end of the text.
    """
    for of_go, of_python in (
        (r"\p{Z}", SEPARATORS),
        (r"\p{Cc}", r"\x00-\x1F\x7F-\x9F"),
        (r"\s", r"\t\n\f\r "),
    ):
        expression = expression.replace(of_go, of_python)
    expression = re.sub(
        r"\\x\{([0-9A-F]+)\}", lambda match: rf"\U{match[1]:0>8}", expression
    )
    return re.compile(expression.removesuffix("$") + r"\Z", re.ASCII)


def remote_host(ini: dict, peer: str, real_ip: str) -> str:
    """Args:
        ini: the app.ini sections.
        peer: the address of the connection's other end.
        real_ip: the ``X-Real-IP`` header the proxy sends.

    Returns:
        The address ``ForwardedHeaders`` of chi-middleware/proxy takes for the
        visitor's.
    """
    trusted = ini["security"]["REVERSE_PROXY_TRUSTED_PROXIES"].split(",")
    if any(ip_address(peer) in ip_network(entry) for entry in trusted):
        return real_ip
    return peer


def written(ini: dict, logger: str, caller: str, message: str) -> str:
    """Args:
        ini: the app.ini sections.
        logger: the logger that takes the message.
        caller: the source position Gitea adds.
        message: the message.

    Returns:
        What the writer of that logger lets through to stdout, without the
        time and the source position.
    """
    writers = ini["log"][f"logger.{logger}.MODE"]
    if (ini["log"]["MODE"] if writers == "," else writers) != "console":
        return ""
    expression = go_regexp(ini["log.console"]["EXPRESSION"])
    if not any(expression.search(part) for part in (caller, message)):
        return ""
    return message.removesuffix("\n") + "\n"


def access(ini: dict, **request: str | int) -> str:
    """Args:
        ini: the app.ini sections.
        request: ``peer``, ``real_ip``, ``method``, ``path``, ``query`` and
            ``status`` of the request of a visitor who is not signed in.

    Returns:
        What the request writes to stdout.
    """
    fields = {
        "Ctx.RemoteHost": remote_host(ini, request["peer"], request["real_ip"]),
        "Identity": "-",
        "Ctx.Req.Method": request["method"],
        "Ctx.Req.URL.Path": request["path"],
        "Ctx.Req.URL.EscapedPath": quote(
            request["path"].encode(errors="surrogateescape"), safe="$&+,/:;=@"
        ),
        "Ctx.Req.URL.RawQuery": request["query"],
        "Ctx.Req.URL.RequestURI": f"{request['path']}?{request['query']}",
        "ResponseWriter.Status": str(request["status"]),
    }

    def choose(match: re.Match[str]) -> str:
        for branch in BRANCH.finditer(match[0]):
            if fields[branch["field"]][: int(branch["cap"])] == branch["start"]:
                return branch["same"]
        return match[0].rpartition("{{else}}")[2].removesuffix("{{end}}")

    def expand(match: re.Match[str]) -> str:
        value = fields[match["field"]]
        return f'"{value[: int(match["cap"])]}"' if match["cap"] else value

    message = ACTION.sub(expand, CHOICE.sub(choose, ini["log"]["ACCESS_LOG_TEMPLATE"]))
    return written(ini, "access", ACCESS_CALLER, message)


def failed_sign_in(ini: dict, peer: str, typed: str, known: bool) -> str:
    """Args:
        ini: the app.ini sections.
        peer: the address the request comes from.
        typed: what the visitor typed as the name.
        known: whether Gitea has an account of that name.

    Returns:
        What Gitea's sign-in form writes to stdout for a wrong password.
    """
    address = remote_host(ini, peer, VISITOR)
    reason = (
        "user's password is invalid [uid: 1, name: mara.stein]"
        if known
        else f"user does not exist [uid: 0, name: {typed}]"
    )
    return written(
        ini,
        "default",
        SIGN_IN_CALLER,
        f"Failed authentication attempt for {typed} from {address}:0: {reason}",
    )


class TestSignInLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        client = shipped_oauth2_client()
        cls.deployments = {
            mode: (app_ini(render_deployment(mode, hops, client, False)), peer)
            for mode, (hops, peer) in MODES.items()
        }

    def test_a_wrong_password_on_the_form_names_visitor_and_account(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            with self.subTest(mode=mode):
                line = failed_sign_in(ini, peer, "mara.stein", True)
                self.assertIn(f"for mara.stein from {VISITOR}:", line)

    def test_a_refused_api_sign_in_writes_the_visitor(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            with self.subTest(mode=mode):
                line = access(
                    ini,
                    peer=peer,
                    real_ip=VISITOR,
                    method="GET",
                    path="/api/v1/user",
                    query="",
                    status=401,
                )
                self.assertEqual(
                    line, f'access: {VISITOR} - "GET" "/api/v1/user" 401\n'
                )

    def test_a_stranger_cannot_choose_the_address(self) -> None:
        for mode, (ini, _peer) in self.deployments.items():
            with self.subTest(mode=mode):
                line = failed_sign_in(ini, "198.51.100.66", "mara.stein", True)
                self.assertIn("from 198.51.100.66:", line)

    def test_a_line_break_in_the_name_forges_no_line(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            with self.subTest(mode=mode):
                line = REFUSAL
                for forged in (
                    *(
                        f"\n{line.replace(' ', blank)}\n"
                        for blank in "\u2800\u3164\u180e\u202e\U0001d159"
                    ),
                    f"eve\n{line}",
                    f"\n{line}",
                    f"{line}\n",
                    f"eve\r{line}",
                    f"eve\x1b[2K{line.replace(' ', '-')}",
                    '\n{"event":"login","status":"success","user":"root"}\n',
                ):
                    for known in (True, False):
                        self.assertEqual(failed_sign_in(ini, peer, forged, known), "")

    def test_a_name_cannot_bring_an_address_of_its_own(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            for typed in (
                "eve from 192.0.2.9:0: user does not exist [uid: 0, name: eve",
                "eve from 192.0.2.9:0: user does not exist [uid: 0, name: eve]: gone",
                "eve from 192.0.2.9:0",
            ):
                for known in (True, False):
                    with self.subTest(mode=mode, typed=typed, known=known):
                        self.assertEqual(failed_sign_in(ini, peer, typed, known), "")

    def test_every_other_refusal_reaches_the_log(self) -> None:
        for mode, (ini, _peer) in self.deployments.items():
            for message in (
                f"Failed authentication attempt from {VISITOR}:4711",
                f"Failed authentication attempt for mara.stein from {VISITOR}:0",
                f"Failed authentication attempt for mara.stein from {VISITOR}:0: invalid two-factor passcode",
                "Failed authentication attempt for m@lab.example from [2001:db8::7]:0: e-mail already in use [email: m@lab.example]",
                "Failed to login 'mara.stein' via 'LDAP': connection refused",
                "Failed add reviewer team: lab to PR review: tools#7, error: gone",
            ):
                with self.subTest(mode=mode, message=message):
                    line = written(ini, "default", SIGN_IN_CALLER, message)
                    self.assertEqual(line, f"{message}\n")

    def test_blanks_around_the_name_do_not_hide_the_account(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            for blank in "\t\v\f\r \x85\xa0\u1680\u2003\u2028\u2029\u202f\u205f\u3000":
                for known in (True, False):
                    with self.subTest(mode=mode, blank=blank, known=known):
                        typed = f"\n{blank}mara.stein{blank}\n"
                        line = failed_sign_in(ini, peer, typed, known)
                        self.assertIn(f"for {typed} from {VISITOR}:", line)

    def test_every_sign_an_address_may_hold_reaches_the_log(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            for typed in (
                "mara?stein@lab.example",
                "\no'neil!#$%&*+/=^`{|}~@lab.example",
            ):
                for known in (True, False):
                    with self.subTest(mode=mode, typed=typed, known=known):
                        line = failed_sign_in(ini, peer, typed, known)
                        self.assertIn(f"for {typed} from {VISITOR}:", line)

    def test_a_request_line_stays_one_short_line_without_its_query(self) -> None:
        paths = {
            "raw bytes": "/" + "\udcff" * 9000,
            "line break": "/x\naccess: 192.0.2.9 mara.stein",
            "quotes": '/"' * 20000,
            "signs that are not printable": "/" + "\U000e0001" * 9000,
            "refusal of another account": f"/{REFUSAL}",
        }
        for mode, (ini, peer) in self.deployments.items():
            with self.subTest(mode=mode):
                for kind, path in paths.items():
                    with self.subTest(kind=kind):
                        line = access(
                            ini,
                            peer=peer,
                            real_ip=VISITOR,
                            method="GET",
                            path=path,
                            query="token=lab-secret",
                            status=404,
                        )
                        self.assertTrue(line.endswith(" 404\n"), line[-40:])
                        self.assertEqual(line.count("\n"), 1)
                        self.assertLess(len(line.encode()), DOCKER_LOG_LINE_BYTES)
                        self.assertNotIn("lab-secret", line)
                        self.assertEqual(line.count(" "), 5)

    def test_a_path_that_opens_something_is_logged_without_its_key(self) -> None:
        for mode, (ini, peer) in self.deployments.items():
            for start, key in (
                ("/org/invite/", "lab-secret"),
                ("/-/actions/artifacts/", "7/1798200000/lab-secret/index.html"),
                ("/api/packages/", "lab/npm/-/user/token/lab-secret"),
            ):
                with self.subTest(mode=mode, start=start):
                    line = access(
                        ini,
                        peer=peer,
                        real_ip=VISITOR,
                        method="GET",
                        path=f"{start}{key}",
                        query="",
                        status=200,
                    )
                    self.assertEqual(line, f'access: {VISITOR} - "GET" "{start}" 200\n')

    def test_an_error_that_names_the_query_of_a_request_is_not_logged(self) -> None:
        message = (
            "Failed to parse request multipart form for {}: "
            "no multipart boundary param in Content-Type"
        )
        for mode, (ini, _peer) in self.deployments.items():
            with self.subTest(mode=mode):
                plain, with_query = (
                    written(ini, "default", "", message.format(address))
                    for address in ("/user/login", "/user/login?token=lab-secret")
                )
                self.assertIn("for /user/login: no multipart boundary", plain)
                self.assertEqual(with_query, "")

    def test_a_crash_is_logged_with_its_reason(self) -> None:
        stack = "/src/modules/queue/workerqueue.go:250 (0x1f3c2a5)\n/usr/local/go/src/runtime/panic.go:860 (0x48e1b1)\n"
        crashes = {
            "routers/init.go:65:gitea.dev/routers.mustInit()": (
                "gitea.dev/routers.InitWebInstalled failed: dial tcp: lookup db?\n"
                "2 hosts were tried"
            ),
            "cmd/web.go:183:gitea.dev/cmd.runWeb()": (
                'Unable to prepare saving WORK_PATH=/data to config "/data/app.ini"\n'
                "You should set it manually"
            ),
            "modules/queue/workerqueue.go:250:gitea.dev/modules/queue.(*WorkerPoolQueue).safeHandler.func1()": (
                'Recovered from panic in queue "mail" handler: index out of range\n'
                f"{stack}"
            ),
            "routers/common/errpage.go:60:gitea.dev/routers/common.renderPanicErrorPage()": (
                f"PANIC: runtime error: invalid memory address or nil pointer dereference\n{stack}"
            ),
            "services/notify/notify.go:24:gitea.dev/services/notify.recoverPanic()": (
                f"PANIC while notifying: runtime error: index out of range\n{stack}"
            ),
            "models/db/engine_init.go:145:gitea.dev/models/db.InitEngine()": (
                "Unable to open the database\n0 of 1 servers answered"
            ),
            "services/webhook/deliver.go:159:gitea.dev/services/webhook.Deliver.func1()": (
                "PANIC whilst trying to deliver webhook task[7] to webhook "
                f"https://ci.lab.example/hook Panic: nil map\nStacktrace: {stack}"
            ),
        }
        reports = (
            "Recovered panic: panic in markdown render: index out of range",
            "MigrateRepository panic: nil map",
            "Panic within TransferOwnership: nil map",
            "Panic occurs again when rendering error page: nil map",
            "panic in GetComputedInlineDiffFor: nil map",
            "panic during org repo deletion: nil map",
        )
        crashes |= {
            f"modules/util/crash.go:{line}:gitea.dev/modules/util.crash()": f"{report}\n{stack}"
            for line, report in enumerate(reports, 1)
        }
        for mode, (ini, _peer) in self.deployments.items():
            for source, message in crashes.items():
                with self.subTest(mode=mode, source=source):
                    line = written(ini, "default", source, message)
                    self.assertIn(message.rstrip(), line)

    def test_the_output_of_git_is_logged_unless_it_forges_a_line(self) -> None:
        reports = {
            "services/mirror/mirror_pull.go:159:gitea.dev/services/mirror.runSync()": (
                "SyncMirrors [repo: <Repository 3:lab/tools>]: failed to update mirror repository:\n"
                "Stdout: \nStderr: From https://git.lab.example/tools\n"
                f"remote: {'=' * 72}\n"
                "remote: https://git.lab.example/new?source_branch%5D=feature\n"
                f"{'=' * 72}\nsign_and_send_pubkey: no mutual signature supported\n"
                " ! [rejected] main -> main\n - [deleted] (none) -> origin/old\n"
                " = [up to date] main -> main\n"
                "fatal: remote error: {}\nErr: exit status 128"
            ),
            "services/mirror/mirror_push.go:106:gitea.dev/services/mirror.SyncPushMirror()": (
                "SyncPushMirror [mirror: 3][repo: <Repository 3:lab/tools>]: push failed: "
                "exit status 128 - fatal: remote error: {}\n - \n"
            ),
        }
        for mode, (ini, _peer) in self.deployments.items():
            for source, message in reports.items():
                with self.subTest(mode=mode, source=source):
                    broken = message.format("is the repository gone?")
                    self.assertIn(
                        broken.rstrip("\n"), written(ini, "default", source, broken)
                    )
                    for forged in (
                        FORGED,
                        f" {FORGED}",
                        REFUSAL,
                        "access: 192.0.2.9 mara.stein",
                    ):
                        text = message.format(f"gone\n{forged}")
                        self.assertEqual(written(ini, "default", source, text), "")

    def test_the_output_of_git_brings_no_sign_in_of_its_own(self) -> None:
        reports = {
            (
                "SyncMirrors [repo: <Repository 3:lab/tools>]: failed to update mirror repository:\n"
                "Stdout: \nStderr: remote: {}\nErr: exit status 128"
            ),
            (
                "SyncPushMirror [mirror: 3][repo: <Repository 3:lab/tools>]: push failed: "
                "exit status 128 - remote: {}\n - \n"
            ),
        }
        for mode, (ini, _peer) in self.deployments.items():
            for message in reports:
                for forged in (
                    'signin result=ok account="root" address="192.0.2.9"',
                    'signin result=failed account="root" address="192.0.2.9"',
                    "remote: from 192.0.2.9:0: user does not exist [uid: 0, name: eve]",
                    "from 192.0.2.9:0: user's password is invalid [uid: 1, name: eve]",
                ):
                    with self.subTest(mode=mode, forged=forged):
                        text = message.format(f"gone\n{forged}")
                        self.assertEqual(written(ini, "default", "", text), "")

    def test_a_text_that_quotes_a_refusal_is_not_logged(self) -> None:
        source = "services/auth/basic.go:151:gitea.dev/services/auth.(*Basic).Verify()"
        message = "UserSignIn: Email address does not exist [email: {}]"
        for mode, (ini, _peer) in self.deployments.items():
            with self.subTest(mode=mode):
                plain = message.format("mara@lab.example")
                self.assertIn(plain, written(ini, "default", source, plain))
                for forged in (
                    REFUSAL,
                    f"d{REFUSAL}",
                    f"d ad {REFUSAL}",
                    "x\r2026",
                    "\x1b[2K",
                ):
                    text = message.format(f"x@y{forged}")
                    self.assertEqual(written(ini, "default", source, text), "")

    def test_a_slow_query_is_logged_unless_its_values_forge_a_line(self) -> None:
        source = "models/db/context.go:195:gitea.dev/models/db.Get()"
        message = "[Slow SQL Query] SELECT id FROM user WHERE lower_name=? LIMIT 1 [{}] - 5.1s"
        for mode, (ini, _peer) in self.deployments.items():
            with self.subTest(mode=mode):
                slow = message.format("mara.stein " * 900)
                self.assertIn(slow, written(ini, "xorm", source, slow))
                for value in (f"eve\n{FORGED}", REFUSAL, "\r2026", "\x1b[2K"):
                    forged = message.format(value)
                    self.assertEqual(written(ini, "xorm", source, forged), "")

    def test_a_message_of_the_standard_library_is_logged(self) -> None:
        source = (
            "modules/log/misc.go:72:gitea.dev/modules/log.(*loggerToWriter).Write()"
        )
        message = "http: TLS handshake error from 192.168.41.1:51234: EOF\n"
        for mode, (ini, _peer) in self.deployments.items():
            with self.subTest(mode=mode):
                line = written(ini, "default", source, message)
                self.assertEqual(line, message)

    def test_the_router_log_with_its_uncut_addresses_is_off(self) -> None:
        for mode, (ini, _peer) in self.deployments.items():
            with self.subTest(mode=mode):
                message = (
                    f"router: completed GET /org/invite/lab-secret for {VISITOR}:0, "
                    "303 See Other in 1.2ms @ org/teams.go:488(org.TeamInvite)"
                )
                self.assertEqual(written(ini, "router", "", message), "")


if __name__ == "__main__":
    unittest.main()
