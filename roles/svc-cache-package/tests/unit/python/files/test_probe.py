# covers: roles/svc-cache-package/** roles/svc-cache-package/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import importlib.util
import os
import re
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from string import Template

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.render import upstreams_conf
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/svc-cache-package"
MODULE_PATH = ROLE_DIR / "tests/e2e/cli/probe.py"
MARKER = load_yaml(ROLE_DIR / ROLE_FILE_VARS_MAIN)["CACHE_PACKAGE_BACKEND_MARKER"]

ENV = {
    "CACHE_PACKAGE_TEST_BACKEND_MARKER": MARKER,
    "CACHE_PACKAGE_TEST_CERTS_DIR": "/etc/nginx/certs",
    "CACHE_PACKAGE_TEST_CONTAINER": "package-cache",
    "CACHE_PACKAGE_TEST_FRONTEND": "package-cache-frontend",
    "CACHE_PACKAGE_TEST_HOSTS": "[]",
    "CACHE_PACKAGE_TEST_PORT": "8081",
    "CACHE_PACKAGE_TEST_REPOS": "{}",
}

spec = importlib.util.spec_from_file_location("cache_package_probe", MODULE_PATH)
probe = importlib.util.module_from_spec(spec)
with mock.patch.dict(os.environ, ENV):
    spec.loader.exec_module(probe)

TARGET = "registry.ollama.ai/ on port 443"
REPO = "raw-ollama-registry"
UNREACHED = f"did not reach repository {REPO}"
UPSTREAM_UNREACHED = f"Nexus could not reach upstream for repository {REPO}"


def head(status: str, timing: str | None, marker: str = MARKER) -> str:
    lines = [f"HTTP/1.1 {status}", "Server: nginx/1.31.0", "Content-Type: text/html"]
    if timing is not None:
        lines.append(f"{marker}: {timing}")
    return "\r\n".join(lines) + "\r\n"


def verdict(text: str) -> str:
    return probe.proxied_verdict(TARGET, REPO, text, MARKER)


class TestNexusAnswered(unittest.TestCase):
    def test_an_upstream_503_relayed_by_nexus_passes(self) -> None:
        self.assertEqual(
            verdict(head("503 Service Unavailable", "0.412")),
            "",
            "registry.ollama.ai answers 503 on its root and Nexus relays it; "
            "that is the upstream's answer, not the frontend's",
        )

    def test_a_nexus_404_passes(self) -> None:
        self.assertEqual(verdict(head("404 Not Found", "0.003")), "")

    def test_a_mirror_sibling_that_answered_passes(self) -> None:
        self.assertEqual(verdict(head("200 OK", "0.008 : 0.031")), "")

    def test_a_mirror_sibling_answering_after_an_unreachable_primary_passes(
        self,
    ) -> None:
        self.assertEqual(verdict(head("200 OK", "- : 0.031")), "")

    def test_a_second_peer_that_answered_passes(self) -> None:
        self.assertEqual(verdict(head("200 OK", "-, 0.012")), "")


class TestNexusCouldNotReachUpstream(unittest.TestCase):
    def test_a_nexus_502_fails(self) -> None:
        failure = verdict(head("502 Bad Gateway", "0.087"))
        self.assertIn(UPSTREAM_UNREACHED, failure)
        self.assertNotIn(UNREACHED, failure)

    def test_a_mirror_whose_sibling_also_answered_502_fails(self) -> None:
        self.assertIn(
            UPSTREAM_UNREACHED, verdict(head("502 Bad Gateway", "0.008 : 0.031"))
        )


class TestNginxDidNotReachNexus(unittest.TestCase):
    def test_a_refused_connection_to_nexus_fails(self) -> None:
        failure = verdict(head("502 Bad Gateway", "-"))
        self.assertIn(UNREACHED, failure)
        self.assertIn("'502'", failure)

    def test_a_timed_out_nexus_fails(self) -> None:
        self.assertIn(UNREACHED, verdict(head("504 Gateway Time-out", "-")))

    def test_a_mirror_whose_sibling_got_no_answer_fails(self) -> None:
        self.assertIn(
            UNREACHED,
            verdict(head("502 Bad Gateway", "0.008 : -")),
            "the client sees the response of the last attempt, so an earlier "
            "Nexus answer that was intercepted proves nothing",
        )

    def test_no_response_from_the_frontend_fails(self) -> None:
        failure = verdict("")
        self.assertIn(UNREACHED, failure)
        self.assertIn("answered ''", failure)


class TestNegativeControl(unittest.TestCase):
    def test_the_ci_failure_status_without_the_marker_still_fails(self) -> None:
        self.assertIn(
            UNREACHED,
            verdict(head("503 Service Unavailable", None)),
            "a frontend that dropped the marker must fail instead of passing "
            "on a status the probe can no longer attribute",
        )

    def test_nginxs_own_502_is_not_blamed_on_upstream(self) -> None:
        failure = verdict(head("502 Bad Gateway", "-"))
        self.assertIn(UNREACHED, failure)
        self.assertNotIn(UPSTREAM_UNREACHED, failure)

    def test_a_502_without_the_marker_is_not_blamed_on_upstream(self) -> None:
        failure = verdict(head("502 Bad Gateway", None))
        self.assertIn(UNREACHED, failure)
        self.assertNotIn(UPSTREAM_UNREACHED, failure)

    def test_an_upstream_5xx_nexus_relays_as_503_is_not_a_502(self) -> None:
        self.assertEqual(verdict(head("503 Service Unavailable", "0.412")), "")

    def test_a_200_without_the_marker_fails(self) -> None:
        self.assertIn(UNREACHED, verdict(head("200 OK", None)))

    def test_a_marker_under_another_name_is_not_read(self) -> None:
        self.assertIn(
            UNREACHED,
            verdict(head("503 Service Unavailable", "0.412", marker="X-Other")),
        )

    def test_an_interim_response_does_not_lend_its_headers(self) -> None:
        text = (
            f"HTTP/1.1 100 Continue\r\n{MARKER}: 0.001\r\n\r\n"
            f"{head('502 Bad Gateway', '-')}"
        )
        self.assertIn(UNREACHED, verdict(text))


class TestParseHead(unittest.TestCase):
    def test_header_names_are_matched_case_insensitively(self) -> None:
        text = f"HTTP/2 503\r\n{MARKER.lower()}: 0.2\r\n"
        self.assertEqual(verdict(text), "")

    def test_the_final_response_wins(self) -> None:
        text = f"HTTP/1.1 100 Continue\r\n\r\n{head('503 Service Unavailable', '0.2')}"
        code, headers = probe.parse_head(text)
        self.assertEqual(code, "503")
        self.assertEqual(headers[MARKER.lower()], "0.2")


CANARY = "canary-0123456789abcdef"
PLANTED = ["planted-in-the-query", "planted-in-the-referer"]
IMAGE_LINE = (
    "172.18.0.1 - - [24/Dec/2026:05:18:45 +0000] "
    f'"GET /ubuntu/{CANARY}?token={PLANTED[0]} HTTP/1.1" 404 20 '
    f'"http://example.org/?x={PLANTED[1]}" "curl/8.5.0" "-"\n'
)
FRONTEND_LINE = (
    "172.18.0.1 - - [24/Dec/2026:05:22:08 +0000] "
    f'"GET /ubuntu/{CANARY} HTTP/1.1" 404 20 "http://example.org/" "curl/8.5.0"\n'
)
NEXUS_LINE = (
    "172.18.0.1 - - [24/Dec/2026:05:22:08 +0000] "
    f'"GET /repository/apt-ubuntu/{CANARY} HTTP/1.1" 404 - 20 25 '
    '"curl/8.5.0" [qtp1453138968-35]\n'
)
BOOT_LINE = (
    "2026-12-24 05:22:08,422+0000 INFO  [qtp1453138968-39] *UNKNOWN "
    "org.apache.shiro.session.mgt.AbstractValidatingSessionManager - "
    "Enabling session validation scheduler...\n"
)


def sign_in_record(agent: str, successful: str) -> str:
    return (
        '{"timestamp":"2026-12-24 05:22:08,804+0000","initiator":"*UNKNOWN",'
        '"domain":"security.user","type":"authentication","attributes":'
        '{"failureReasons":["INCORRECT_CREDENTIALS"],'
        f'"wasSuccessful":{successful},"userId":"admin","remoteIp":"172.18.0.1",'
        f'"userAgent":"{agent}","path":"/service/rest"}}}}\n'
    )


class TestAccessVerdict(unittest.TestCase):
    REFERER = '"http://example.org/"'

    def refusal(self, log: str) -> str:
        return probe.access_verdict("frontend", log, CANARY, PLANTED, self.REFERER)

    def test_the_line_of_the_frontend_passes(self) -> None:
        self.assertEqual(self.refusal(BOOT_LINE + FRONTEND_LINE), "")

    def test_the_line_of_nexus_passes_without_a_referer(self) -> None:
        log = BOOT_LINE + NEXUS_LINE
        self.assertEqual(probe.access_verdict("nexus", log, CANARY, PLANTED, ""), "")

    def test_a_line_without_the_referer_fails(self) -> None:
        dropped = FRONTEND_LINE.replace(self.REFERER, '"-"')
        self.assertIn(self.REFERER, self.refusal(dropped + f"seen {self.REFERER}\n"))

    def test_a_log_without_the_request_fails(self) -> None:
        self.assertIn("printed 0 access lines", self.refusal(BOOT_LINE))

    def test_the_format_of_the_nginx_image_fails(self) -> None:
        self.assertIn("printed 0 access lines", self.refusal(IMAGE_LINE))

    def test_a_line_written_twice_fails(self) -> None:
        self.assertIn("printed 2 access lines", self.refusal(FRONTEND_LINE * 2))

    def test_a_query_printed_beside_a_clean_line_fails(self) -> None:
        for word in PLANTED:
            with self.subTest(word=word):
                self.assertIn(word, self.refusal(FRONTEND_LINE + f"seen {word}\n"))


class TestSignInVerdict(unittest.TestCase):
    TRIED = "planted-in-the-sign-in"
    REFUSED = sign_in_record(CANARY, "false")

    def refusal(self, log: str) -> str:
        return probe.sign_in_verdict("package-cache", log, CANARY, self.TRIED)

    def test_a_refused_sign_in_passes(self) -> None:
        self.assertEqual(self.refusal(BOOT_LINE + self.REFUSED), "")

    def test_a_log_without_the_record_fails(self) -> None:
        for log in (
            BOOT_LINE,
            sign_in_record("another-client", "false"),
            sign_in_record(CANARY, "true"),
        ):
            with self.subTest(log=log):
                self.assertIn("printed 0 refused sign-ins", self.refusal(log))

    def test_a_record_written_twice_fails(self) -> None:
        self.assertIn("printed 2 refused sign-ins", self.refusal(self.REFUSED * 2))

    def test_a_printed_password_fails(self) -> None:
        verdict = self.refusal(self.REFUSED + f"tried {self.TRIED}\n")
        self.assertIn("password", verdict)
        self.assertNotIn(self.TRIED, verdict)


class TestApplicationVerdict(unittest.TestCase):
    def refusal(self, log: str) -> str:
        return probe.application_verdict("package-cache", log)

    def test_a_line_of_nexus_itself_passes(self) -> None:
        failed = BOOT_LINE.replace("INFO  [", "ERROR [")
        for line in (BOOT_LINE, failed):
            with self.subTest(line=line):
                self.assertEqual(self.refusal(NEXUS_LINE + line), "")

    def test_requests_and_sign_ins_alone_fail(self) -> None:
        log = NEXUS_LINE + sign_in_record(CANARY, "false")
        self.assertIn("printed no readable line of Nexus", self.refusal(log))

    def test_a_line_whose_message_is_lost_fails(self) -> None:
        lost = BOOT_LINE[: BOOT_LINE.index(" - ")] + " - %PARSER_ERROR[masked]\n"
        self.assertIn("printed no readable line of Nexus", self.refusal(lost))

    def test_the_whole_log_since_the_start_is_judged(self) -> None:
        started = "2026-12-24T05:21:35.123456789Z"
        window = []

        def answer(argv, **_options):
            if argv[1] == "inspect":
                return mock.Mock(stdout=f"{started}\n")
            window.extend(argv[argv.index("--since") + 1 :])
            return mock.Mock(stdout=NEXUS_LINE.encode(), stderr=BOOT_LINE.encode())

        with (
            mock.patch.object(probe.subprocess, "run", side_effect=answer),
            mock.patch.object(probe, "failures", []) as failures,
        ):
            probe.check_nexus_prints_its_own_lines()

        self.assertEqual(window, [started, "package-cache"])
        self.assertEqual(failures, [])


class TestContainerLog(unittest.TestCase):
    def test_a_log_that_takes_too_long_is_judged_as_far_as_it_came(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            command = Path(folder) / "container"
            command.symlink_to(Path(__file__).parent / "fixtures/slow_log.sh")
            with (
                mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"}),
                mock.patch.object(probe, "TIMEOUT", 1),
            ):
                self.assertEqual("first\n", probe.container_log("package-cache", "2m"))


class TestNexusFindsItsLogFiles(unittest.TestCase):
    STARTED = "2026-12-24T05:22:01.123456789Z"
    START = 1798089721
    EMPTY = f"{START - 900} 0 stdout.log\n"

    def refusal(self, listed: str) -> str:
        def answer(argv, **_options):
            stdout = self.STARTED if argv[1] == "inspect" else listed
            return mock.Mock(returncode=0, stdout=stdout)

        with (
            mock.patch.object(probe.subprocess, "run", side_effect=answer),
            mock.patch.object(probe, "failures", []) as failures,
        ):
            probe.check_nexus_finds_its_log_files()
        return "".join(failures)

    def test_a_task_log_of_this_start_passes(self) -> None:
        listed = f"{self.EMPTY}{self.START + 6} 731 tasks/secrets.migration-1.log"
        self.assertEqual(self.refusal(listed), "")

    def test_task_logs_of_an_earlier_start_fail(self) -> None:
        listed = f"{self.EMPTY}{self.START - 30} 731 tasks/secrets.migration-1.log"
        self.assertIn("a task log with content", self.refusal(listed))

    def test_an_empty_task_log_fails(self) -> None:
        listed = f"{self.EMPTY}{self.START + 6} 0 tasks/secrets.migration-1.log"
        self.assertIn("a task log with content", self.refusal(listed))

    def test_a_main_log_that_is_missing_or_written_fails(self) -> None:
        task = f"{self.START + 6} 731 tasks/secrets.migration-1.log"
        for main in ("", f"{self.START + 6} 99 stdout.log\n"):
            with self.subTest(main=main):
                self.assertIn("an empty stdout.log", self.refusal(main + task))


class TestNexusAccessLine(unittest.TestCase):
    def test_only_the_query_of_the_request_is_cut(self) -> None:
        pattern, kept = re.search(
            r"%replace\(%msg\)\{'(.+)', '\$(\d)'\}",
            read_text(str(ROLE_DIR / "files/logback.xml")),
        ).groups()
        clean = NEXUS_LINE.replace("curl/8.5.0", "bot (http://example.org/?a=1)")
        raw = clean.replace(CANARY, f"{CANARY}?token={PLANTED[0]}")
        self.assertEqual(re.sub(pattern, rf"\{kept}", raw), clean)


class TestFrontendContract(unittest.TestCase):
    LINE = f"add_header {MARKER} $upstream_header_time always;"

    def setUp(self) -> None:
        self.lines = [line.strip() for line in upstreams_conf().splitlines()]

    def test_the_frontend_emits_the_marker(self) -> None:
        self.assertIn(
            self.LINE,
            self.lines,
            "without 'always' nginx adds the header to 2xx and 3xx only, so "
            "the 5xx the probe has to attribute would carry no marker",
        )

    def test_the_marker_is_set_above_every_server_block(self) -> None:
        first_server = next(
            index for index, line in enumerate(self.lines) if line == "server {"
        )
        self.assertLess(self.lines.index(self.LINE), first_server)

    def test_no_block_sets_its_own_add_header(self) -> None:
        self.assertEqual(
            [line for line in self.lines if line.startswith("add_header")],
            [self.LINE],
            "a server or location with its own add_header drops the inherited "
            "marker, and the probe would fail every host behind it",
        )

    def test_every_server_prints_the_request_without_its_query(self) -> None:
        conf = "\n".join(self.lines)
        values = {
            "remote_addr": "172.18.0.1",
            "time_local": "24/Dec/2026:05:22:08 +0000",
            "request": f"GET /ubuntu/{CANARY}?token={PLANTED[0]} HTTP/1.1",
            "request_method": "GET",
            "request_uri": f"/ubuntu/{CANARY}?token={PLANTED[0]}",
            "server_protocol": "HTTP/1.1",
            "status": "404",
            "body_bytes_sent": "20",
            "http_referer": f"http://example.org/?x={PLANTED[1]}",
            "http_user_agent": "curl/8.5.0",
        }
        for source, name, pattern in re.findall(
            r'^map \$(\w+) \$(\w+) \{[^}]*"~\^\(\?<\w+>(.+)\)"', conf, re.MULTILINE
        ):
            values[name] = re.match(pattern, values[source])[0]
        formats = {
            name: Template("".join(re.findall(r"'([^']*)'", body)))
            for name, body in re.findall(
                r"^log_format (\w+)([^;]+);", conf, re.MULTILINE
            )
        }
        for server in conf.split("server {")[1:]:
            with self.subTest(server=server[:120]):
                printed = [
                    formats[name].substitute(values) + "\n"
                    for name in re.findall(
                        r"^access_log /dev/stdout (\w+);", server, re.MULTILINE
                    )
                ]
                self.assertEqual(printed, [FRONTEND_LINE])

    def test_the_probe_is_handed_the_marker_the_role_declares(self) -> None:
        (line,) = [
            line
            for line in read_text(str(ROLE_DIR / "templates/test.env.j2")).splitlines()
            if line.startswith("CACHE_PACKAGE_TEST_BACKEND_MARKER=")
        ]
        rendered = (
            Environment(
                undefined=StrictUndefined,
                autoescape=select_autoescape(default_for_string=False),
            )
            .from_string(line)
            .render(CACHE_PACKAGE_BACKEND_MARKER=MARKER)
        )
        self.assertEqual(rendered.partition("=")[2], MARKER)


if __name__ == "__main__":
    unittest.main()
