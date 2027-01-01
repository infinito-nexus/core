# covers: roles/sys-svc-log-collector/** roles/sys-svc-log-collector/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-prx-openresty/** roles/web-app-grafana/** roles/web-svc-loki/meta/services.yml roles/web-svc-loki/tests/e2e/cli/loki_probe.py
import http
import importlib
import itertools
import json
import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text

collector = importlib.import_module(
    "roles.sys-svc-log-collector.tests.unit.python.templates.test_collector_alloy"
)
loki_probe = importlib.import_module("roles.web-svc-loki.tests.e2e.cli.loki_probe")

APP = "web-app-nextcloud"
CLF = "[24/Dec/2026:12:00:00 +0000]"
CADDY = (
    '{"level":"error","ts":1766577600.123,"logger":"http.log.access.log0",'
    '"msg":"handled request","request":{"remote_ip":"172.18.0.1","method":"GET",'
    '"uri":"/panic","headers":{"User-Agent":["curl/8.5 {\\"x\\"}"]}},'
    '"bytes_read":0,"duration":1.2e-05,"size":2511,"status":500,'
    '"resp_headers":{"Server":["Caddy"]}}'
)
VISITS = {
    "combined": {
        "nginx": f'172.18.0.1 - - {CLF} "GET /panic HTTP/1.1" 404 153 "-" "curl/8.5" "203.0.113.7"',
        "user name": f'172.18.0.1 - anna {CLF} "GET /panic HTTP/1.0" 404 153 "-" "-"',
        "ipv6": f'2001:db8::7 - - {CLF} "GET /panic HTTP/1.1" 404 153',
        "quotes in path and agent": f'172.18.0.1 - - {CLF} "GET /\\"panic\\" HTTP/1.1" 404 153 "-" "a \\"b\\""',
        "live test of web-svc-loki": loki_probe.ACCESS_LINE.format(run_id="7"),
        "python http.server": '172.18.0.1 - - [24/Dec/2026 12:00:00] "GET /panic HTTP/1.1" 404 -',
    },
    "oauth2_proxy": {
        "visitor": '172.18.0.1:40222 - 3f1c-77 - - [2026/12/24 12:00:00] app.example GET - "/panic" HTTP/1.1 "curl/8.5" 403 8021 0.001',
        "method with an underscore": '172.18.0.1:40222 - 3f1c-77 - - [2026/12/24 12:00:00] app.example MY_METHOD / "/panic" HTTP/1.1 "curl/8.5" 405 153 0.001',
        "user name, quotes in path and agent": '172.18.0.1 - 3f1c-77 - anna@example.org [2026/12/24 12:00:00] app.example GET / "/\\"panic\\"" HTTP/1.1 "a \\"b\\"" 404 8021 0.001',
    },
    "uvicorn": {
        "ipv4": 'INFO:     172.18.0.1:40222 - "GET /panic HTTP/1.1" 404 Not Found',
        "ipv6": 'INFO:     [2001:db8::7]:40222 - "GET /panic HTTP/1.1" 500 Internal Server Error',
        "websocket": 'INFO:     172.18.0.1:40222 - "WebSocket /panic" 403',
    },
    "caddy": {"named log": CADDY},
}
ERRORS = {
    "a panic": "PANIC: runtime error: invalid memory address",
    "a stack trace that quotes a request": f'RuntimeError: fatal at 172.18.0.1 - - {CLF} "GET /x HTTP/1.1" 500 12',
    "an nginx error log line": '2026/12/24 12:00:00 [error] 31#31: *7 open() "/srv/panic" failed, client: 172.18.0.1, request: "GET /panic HTTP/1.1"',
    "a visitor text with the form behind the error": f'critical: login failed for 172.18.0.1 - - {CLF} "GET / HTTP/1.1" 200 1',
    "a visitor text with the form in front of the error": f'172.18.0.1 - - {CLF} "GET / HTTP/1.1" 200 1 caused a panic',
    "a visitor text with the form behind a clock time and the level": f'12:00:00 CRITICAL user {CLF} "GET / HTTP/1.1" 200 1',
    "a visitor text with the oauth2-proxy form behind a clock time and the level": '12:00:00 - fatal - user [2026/12/24 12:00:00] app.example GET - "/" HTTP/1.1 "-" 200 1 0.001',
    "a visitor text with the oauth2-proxy form and the error for a method": '172.18.0.1 - 3f1c-77 - user [2026/12/24 12:00:00] worker panic - "/" HTTP/1.1 "-" 200 1 0.001',
    "a visitor text with the oauth2-proxy form and the error for an upstream": '172.18.0.1 - 3f1c-77 - user [2026/12/24 12:00:00] worker GET fatal "/" HTTP/1.1 "-" 200 1 0.001',
    "a visitor text with the form behind an address and the error": f'172.18.0.1 - fatal: {CLF} "GET / HTTP/1.1" 200 1',
    "a visitor text with an open quote on both sides of the error": f'172.18.0.1 - - {CLF} " 200 1 is a fatal user, not 172.18.0.1 - - {CLF} " 200 1',
    "a visitor text with the form in front of a quoted error": f'172.18.0.1 - - {CLF} "GET / HTTP/1.1" 200 1 " failed: fatal: no row for "',
    "a combined line with text behind it": f'172.18.0.1 - - {CLF} "GET / HTTP/1.1" 500 1 "-" "-" fatal: worker died',
    "an oauth2-proxy line with text behind it": '172.18.0.1:40222 - 3f1c-77 - - [2026/12/24 12:00:00] app.example GET - "/" HTTP/1.1 "-" 500 1 0.001 fatal: upstream',
    "a uvicorn line with text behind it": 'INFO:     172.18.0.1:40222 - "GET / HTTP/1.1" 500 Internal Server Error, fatal: database is gone',
    "a caddy record with text behind it": f"{CADDY} panic: worker died",
    "a caddy error record": CADDY.replace("http.log.access.log0", "http.log.error"),
}
FRONT_PROXY = {
    "redacted": f'203.0.113.7 - - {CLF} "GET /panic HTTP/2.0" 404 153 "-" "curl/8.5"',
    "debug": (
        f'app.example - 203.0.113.7 {CLF} "GET /panic HTTP/2.0" 404 153 '
        '"User-Agent: curl/8.5" "ReqTime: 0.004" "UpstreamTime: 0.003" '
        '"ReqLength: 512" "BytesSent: 404" "ConnRequests: 1" "X-Forwarded-For: -" '
        '"Scheme: https" "Protocol: HTTP/2.0" "ServerName: app.example"'
    ),
}
STREAMS = {
    "stdout": {
        "__journal_priority": collector.STDOUT_PRIORITY,
        "__journal_priority_keyword": "info",
    },
    "stderr": {
        "__journal_priority": collector.STDERR_PRIORITY,
        "__journal_priority_keyword": "error",
    },
}
ALERT = re.compile(
    collector.LOKI_SERVICES["loki"]["alerting"]["critical_pattern"], re.ASCII
)

_COMPONENT = re.compile(
    r"^(?P<kind>loki(?:\.\w+)+) \"(?P<label>\w+)\" \{\n.*?^\}$",
    re.MULTILINE | re.DOTALL,
)
_FORWARD = re.compile(
    r"^  forward_to\s*= \[(?P<component>[\w.]+)\.receiver\]$", re.MULTILINE
)
_MATCH = re.compile(
    r"^  stage\.match \{\n    selector = (?P<selector>\"[^\n]*\")\n(?P<stages>.*?)\n  \}\n",
    re.MULTILINE | re.DOTALL,
)
_SELECTOR = re.compile(r'\{log_class="(?P<log_class>\w+)"\} \|~ (?P<pattern>".*")')
_STAGE = re.compile(
    r"^    stage\.(?P<kind>\w+) \{\n      values = (?P<values>.+)\n    \}$",
    re.MULTILINE,
)
_PAIR = re.compile(r'(\w+) = ("(?:[^"\\]|\\.)*")')


def _labels(rendered: str, application: str, container: str, stream: str) -> dict:
    """
    Args:
        rendered: the rendered collector pipeline.
        application: the application id of the container.
        container: the container name.
        stream: the stream the container writes to, a key of STREAMS.

    Returns:
        The labels the relabel rules give a line of the container.
    """
    journal = {
        collector.APPLICATION_FIELD: application,
        "__journal_container_name": container,
        "__journal__systemd_unit": "docker.service",
        "__journal_syslog_identifier": application,
        **STREAMS[stream],
    }
    labels = collector._relabel(collector._rules(rendered), journal)
    return {name: value for name, value in labels.items() if name[:2] != "__"}


def _passed(rendered: str, source: str) -> str:
    """
    Args:
        rendered: the rendered collector pipeline.
        source: the component the line enters by.

    Returns:
        The components a line passes from its source to the push, in that order.
    """
    components = {
        f"{m['kind']}.{m['label']}": m[0] for m in _COMPONENT.finditer(rendered)
    }
    name, passed = source, []
    while name != "loki.write.loki":
        passed.append(components.pop(name))
        name = _FORWARD.search(passed[-1])["component"]
    return "\n".join(passed)


def _process(rendered: str, labels: dict, message: str) -> tuple[dict, dict]:
    """
    Args:
        rendered: the rendered collector pipeline.
        labels: the labels the line enters the process stages with.
        message: the text of the line.

    Returns:
        The stream labels and the structured metadata the line reaches Loki with.
    """
    stream, metadata = dict(labels), {}
    pod = labels.get("source") == "pods"
    source = "loki.source.file.pods" if pod else "loki.source.journal.host"
    for match in _MATCH.finditer(_passed(rendered, source)):
        selector = _SELECTOR.fullmatch(json.loads(match["selector"]))
        if selector is None:
            continue
        pattern = re.compile(json.loads(selector["pattern"]), re.ASCII)
        if stream["log_class"] != selector["log_class"] or not pattern.search(message):
            continue
        stages = {stage["kind"]: stage["values"] for stage in _STAGE.finditer(match[0])}
        for name, given in _PAIR.findall(stages["structured_metadata"]):
            label = json.loads(given) or name
            if label in stream:
                metadata[name] = stream.pop(label)
        for name, value in _PAIR.findall(stages["static_labels"]):
            stream[name] = json.loads(value)
    return stream, metadata


def _raises_alert(rendered: str, stream: str, message: str) -> bool:
    labels, _ = _process(rendered, _labels(rendered, APP, APP, stream), message)
    return labels["log_class"] == "application" and bool(ALERT.search(message))


class TestAccessLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rendered = collector._render()

    def assert_every_visit(self, rendered: str, forms: list, raises: bool) -> None:
        for form, stream in itertools.product(forms, STREAMS):
            for name, message in VISITS[form].items():
                with self.subTest(form=form, line=name, stream=stream):
                    self.assertIs(raises, _raises_alert(rendered, stream, message))

    def test_a_visit_to_panic_raises_no_alert(self) -> None:
        self.assert_every_visit(self.rendered, list(VISITS), raises=False)

    def test_a_uvicorn_visit_raises_no_alert_with_any_status(self) -> None:
        for status in http.HTTPStatus:
            if status < http.HTTPStatus.OK:
                continue
            message = f'INFO:     172.18.0.1:40222 - "GET /panic HTTP/1.1" {status.value} {status.phrase}'
            with self.subTest(status=status.value):
                self.assertFalse(_raises_alert(self.rendered, "stdout", message))

    def test_an_error_of_an_app_raises_the_alert(self) -> None:
        for (name, message), stream in itertools.product(ERRORS.items(), STREAMS):
            with self.subTest(line=name, stream=stream):
                self.assertTrue(_raises_alert(self.rendered, stream, message))

    def test_the_access_lines_of_an_app_are_one_stream(self) -> None:
        messages = [m for lines in VISITS.values() for m in lines.values()]
        found = set()
        for container, stream, message in itertools.product(
            ("nextcloud", "nextcloud-web"), STREAMS, messages
        ):
            labels = _labels(self.rendered, APP, container, stream)
            reached, _ = _process(self.rendered, labels, message)
            found.add(tuple(sorted(reached.items())))
        self.assertEqual(1, len(found))

    def test_an_access_line_keeps_container_and_level_as_metadata(self) -> None:
        labels = _labels(self.rendered, APP, "nextcloud-api", "stderr")
        _, metadata = _process(self.rendered, labels, VISITS["uvicorn"]["ipv4"])
        self.assertEqual({"container": "nextcloud-api", "level": "error"}, metadata)

    def test_the_lines_of_a_pod_are_told_apart_the_same_way(self) -> None:
        rendered = collector._render(kubernetes=True)
        labels = {
            "application": APP,
            "container": "web",
            "log_class": "application",
            "source": "pods",
        }
        lines = [
            *(("access", line) for form in VISITS.values() for line in form.values()),
            *(("application", line) for line in ERRORS.values()),
        ]
        for log_class, message in lines:
            with self.subTest(line=message):
                reached, _ = _process(rendered, labels, message)
                self.assertEqual(log_class, reached["log_class"])

    def test_the_front_proxy_keeps_class_and_labels_in_both_formats(self) -> None:
        labels = _labels(self.rendered, collector.PROXY, "openresty", "stdout")
        for name, message in FRONT_PROXY.items():
            with self.subTest(format=name):
                self.assertEqual("access", labels["log_class"])
                self.assertEqual((labels, {}), _process(self.rendered, labels, message))

    def test_negative_control_without_the_stage_every_visit_raises_the_alert(
        self,
    ) -> None:
        source = read_text(str(PROJECT_ROOT / collector.TEMPLATE))
        start = source.index("  stage.match {")
        end = source.index("  forward_to = [loki.process.redact.receiver]")
        rendered = collector._render(source[:start] + source[end:])
        self.assert_every_visit(rendered, list(VISITS), raises=True)

    def test_negative_control_past_the_stage_every_visit_raises_the_alert(self) -> None:
        source = read_text(str(PROJECT_ROOT / collector.TEMPLATE))
        rendered = collector._render(
            source.replace(
                "[loki.process.classify.receiver]", "[loki.process.redact.receiver]"
            )
        )
        self.assert_every_visit(rendered, list(VISITS), raises=True)

    def test_negative_control_without_its_form_a_visit_raises_the_alert(self) -> None:
        for form in collector.ACCESS_LINES:
            others = {k: v for k, v in collector.ACCESS_LINES.items() if k != form}
            rendered = collector._render(access_lines=others)
            self.assert_every_visit(rendered, [form], raises=True)


if __name__ == "__main__":
    unittest.main()
