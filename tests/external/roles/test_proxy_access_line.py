"""External: runs the OpenResty image that svc-prx-openresty pins on Docker Hub."""

from __future__ import annotations

import importlib
import unittest
from collections import Counter
from typing import ClassVar

from tests.utils.every_vhost import (
    DOMAIN,
    FRONT_PROXY_ROLES,
    ONION,
    REDIRECT_APPLICATIONS,
    EveryVhost,
)
from tests.utils.openresty import Proxy, Request, command, image, pull
from utils.annotations.message import warning

from .test_e2e_playwright_spec_secrets_masked import NETWORK_FAILURE

_samples = importlib.import_module(
    "roles.sys-svc-webserver-core.tests.unit.python.templates._request_samples"
)

BLOG = f"blog.{DOMAIN}"
UPGRADE = (("Upgrade", "websocket"), ("Connection", "Upgrade"))
ABOVE_ROOT = "/../../etc/passwd"
MATRIX = ("web-app-matrix",)
SECRET = "s3cr3t-value"
SECRET_HEADERS = (
    ("Cookie", f"session={SECRET}"),
    ("Authorization", f"Bearer {SECRET}"),
    ("Referer", f"https://{BLOG}/wiki/Main?token={SECRET}#{SECRET}"),
)
REFERERS = {
    f"https://{BLOG}/password/reset/{SECRET}": f"https://{BLOG}/password/reset/[redacted]",
    f"https://{BLOG}/%70assword%2Freset/{SECRET}": f"https://{BLOG}/password/reset/[redacted]",
    f"https://{BLOG}/login%3Ftoken={SECRET}": f"https://{BLOG}/login",
    f"https://alice:{SECRET}@{BLOG}/x": f"https://{BLOG}/x",
    f"https://alice:a%2F{SECRET}@{BLOG}/x": f"https://{BLOG}/x",
    f"https://alice:a%23{SECRET}@{BLOG}/x": f"https://{BLOG}/x",
    f"https://{BLOG}/reset_password/{SECRET}": f"https://{BLOG}/reset_password/[redacted]",
    f"https://a:b@{BLOG}/, https://alice:{SECRET}@{BLOG}/x": f"https://{BLOG}/, https://{BLOG}/x",
    f"https:%2F%2Falice:{SECRET}@?x": "-",
    f"alice:{SECRET}@": "-",
}
FORGED_AGENT = 'a" "web-app-x" "sqli" "onion'
LONG = 30000
LONG_TARGETS = {
    "percent": "/?%" + "25" * (LONG // 2),
    "slashes": "/?q=" + "/=" * (LONG // 2),
    "quotes": "/?q=" + "'" * LONG,
}
LONG_REFERERS = {
    "signs": "@" * LONG + "/x/",
    "names": "p@" * (LONG // 2) + "/password/",
    "route": "https://a/password" + "/" * LONG + "reset/x",
}
DOCKER_CUTS_AT = 16384


def requests(vhosts: dict[str, str]) -> dict[str, Request]:
    """Return every request of the run by its label.

    Args:
        vhosts: the application of every vhost.
    """
    found = {}
    for vhost in vhosts:
        host = vhost.replace("*.", "member.")
        tls = not vhost.endswith(".onion")
        found[f"vhost {vhost}"] = Request(host, tls=tls)
        found[f"websocket {vhost}"] = Request(host, tls=tls, headers=UPGRADE)
        if tls:
            found[f"redirect {vhost}"] = Request(host, tls=False)
    for rounds in (1, 2):
        for index, (name, target) in enumerate(_samples.attack_targets(rounds)):
            found[f"attack {rounds} {index} {name}"] = Request(BLOG, target)
    for index, target in enumerate(_samples.HARMLESS_TARGETS):
        found[f"harmless {index}"] = Request(BLOG, target)
    for name, target in LONG_TARGETS.items():
        found[f"long {name}"] = Request(BLOG, target)
    for name, referer in LONG_REFERERS.items():
        found[f"long {name}"] = Request(BLOG, headers=(("Referer", referer),))
    for index, referer in enumerate(REFERERS):
        found[f"referer {index}"] = Request(BLOG, headers=(("Referer", referer),))
    return {
        **found,
        "unknown": Request("nobody.example.org", tls=False),
        "unknown onion": Request(f"nobody.{ONION}", tls=False),
        "secret": Request(BLOG, f"/wiki/?token={SECRET}", headers=SECRET_HEADERS),
        "above root": Request(BLOG, ABOVE_ROOT),
        "above root plain": Request(BLOG, ABOVE_ROOT, tls=False),
    }


class ProxyCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not command():
            raise unittest.SkipTest("no openresty in PATH and no CI job with Docker")
        if complaint := pull():
            if not NETWORK_FAILURE.search(complaint):
                raise RuntimeError(complaint)
            warning(f"the access line was not tested: {complaint}", title=image())
            raise unittest.SkipTest(complaint)


class TestAccessLine(ProxyCase):
    vhosts: ClassVar[dict[str, str]]
    validation: ClassVar[tuple[int, str]]
    statuses: ClassVar[dict[str, int]]
    lines: ClassVar[dict[str, dict[str, str]]]
    refused: ClassVar[list[dict[str, str]]]
    errors: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        harness = EveryVhost("ansible")
        cls.vhosts = {**harness.vhosts(True, True), **REDIRECT_APPLICATIONS}
        proxy = Proxy(
            {
                **harness.vhost_files(FRONT_PROXY_ROLES, True, True),
                **harness.redirect_files(True, True),
                **harness.base_files(True, True, False),
            }
        )
        cls.addClassCleanup(proxy.close)
        cls.validation = proxy.validate()
        with proxy:
            cls.statuses = {
                label: proxy.send(request, label)
                for label, request in requests(cls.vhosts).items()
            }
            proxy.send(Request(BLOG), FORGED_AGENT)
        lines = proxy.access_lines()
        cls.lines = {line["agent"]: line for line in lines}
        cls.refused = [line for line in lines if line["agent"] == "-"]
        cls.errors = proxy.error_log()

    def _fields(self, prefix: str, field: str) -> dict[str, str]:
        return {
            label.removeprefix(prefix): line[field]
            for label, line in self.lines.items()
            if label.startswith(prefix)
        }

    def test_the_proxy_accepts_every_vhost(self) -> None:
        code, output = self.validation
        self.assertEqual(code, 0, output)

    def _redirects(self) -> dict[str, int]:
        return {
            label.removeprefix("redirect "): code
            for label, code in self.statuses.items()
            if label.startswith("redirect ")
        }

    def test_every_request_but_a_redirect_to_https_wrote_one_line(self) -> None:
        redirects = {f"redirect {name}" for name in self._redirects()}
        nameless = self.statuses.keys() - self.lines.keys() - redirects
        self.assertEqual({self.statuses[label] for label in nameless}, {400})
        self.assertEqual(len(self.refused), len(nameless))

    def test_every_vhost_names_its_application(self) -> None:
        self.assertEqual(self._fields("vhost ", "app"), self.vhosts)

    def test_every_websocket_request_names_its_application(self) -> None:
        self.assertEqual(self._fields("websocket ", "app"), self.vhosts)

    def test_every_clearnet_vhost_redirects_plain_http_without_a_line(self) -> None:
        clearnet = [name for name in self.vhosts if not name.endswith(".onion")]
        self.assertGreater(len(clearnet), 100)
        self.assertEqual(self._redirects(), dict.fromkeys(clearnet, 301))
        self.assertEqual(self._fields("redirect ", "app"), {})

    def test_a_host_without_an_application_carries_a_dash(self) -> None:
        for label in ("unknown", "unknown onion"):
            with self.subTest(label=label):
                self.assertEqual(self.lines[label]["app"], "-")
                self.assertEqual(self.lines[label]["status"], "404")

    def test_no_request_reads_an_uninitialized_variable(self) -> None:
        self.assertNotIn("using uninitialized", self.errors)

    def test_only_onion_requests_carry_the_mark(self) -> None:
        self.assertEqual(
            self._fields("vhost ", "onion"),
            {name: "onion" if name.endswith(".onion") else "-" for name in self.vhosts},
        )
        self.assertEqual(self.lines["unknown onion"]["onion"], "onion")

    def test_every_attack_carries_its_class(self) -> None:
        for label, name in self._fields("attack ", "class").items():
            with self.subTest(attack=label):
                self.assertEqual(name, label.rsplit(" ", 1)[1])

    def test_harmless_requests_carry_a_dash(self) -> None:
        for index, name in self._fields("harmless ", "class").items():
            with self.subTest(target=_samples.HARMLESS_TARGETS[int(index)]):
                self.assertEqual(name, "-")

    def test_no_pattern_gives_up_on_a_long_request(self) -> None:
        self.assertEqual(
            self._fields("long ", "class").keys(), {*LONG_TARGETS, *LONG_REFERERS}
        )
        self.assertNotIn("pcre2_match() failed", self.errors)

    def test_a_path_above_the_root_is_classed_though_it_is_refused(self) -> None:
        self.assertEqual(self.statuses["above root"], 400)
        self.assertEqual(self.statuses["above root plain"], 400)
        self.assertEqual({line["class"] for line in self.refused}, {"traversal"})
        self.assertEqual(
            Counter(line["app"] for line in self.refused),
            {"web-app-wordpress": len(self.refused) - 1, "-": 1},
        )

    def test_no_secret_reaches_the_line(self) -> None:
        self.assertNotIn(SECRET, str(self.lines))
        self.assertEqual(self.lines["secret"]["referer"], f"https://{BLOG}/wiki/Main")
        self.assertEqual(
            list(self._fields("referer ", "referer").values()), list(REFERERS.values())
        )

    def test_a_quoted_user_agent_cannot_forge_a_field(self) -> None:
        line = self.lines[FORGED_AGENT.replace('"', r"\x22")]
        self.assertEqual(
            (line["app"], line["class"], line["onion"]), ("web-app-wordpress", "-", "-")
        )


class TestOneVhost(ProxyCase):
    fields: ClassVar[dict[str, str]]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.harness = EveryVhost("compose")
        cls.fields = cls.harness.vhost_files(("web-app-wordpress",), True, True)

    def proxy(self, *, debug: bool, vhosts: dict[str, str]) -> Proxy:
        proxy = Proxy({**vhosts, **self.harness.base_files(True, True, debug)})
        self.addCleanup(proxy.close)
        return proxy

    def test_the_application_table_starts_without_a_warning(self) -> None:
        code, output = self.proxy(debug=False, vhosts={}).validate()
        self.assertEqual(code, 0, output)
        self.assertNotIn("[warn]", output)

    def test_the_table_takes_a_long_onion_name(self) -> None:
        name = f"{'a' * 60}.{'b' * 60}.{ONION}"
        head = "map $server_name $infinito_app {\n"
        files = {
            path: text.replace(head, f'{head}  "{name}" "web-app-wordpress";\n')
            for path, text in self.harness.base_files(True, True, False).items()
        }
        self.assertIn(name, "".join(files.values()))
        proxy = Proxy(files)
        self.addCleanup(proxy.close)
        code, output = proxy.validate()
        self.assertEqual(code, 0, output)

    def test_the_proxy_accepts_the_compose_flavor_of_matrix(self) -> None:
        vhosts = self.harness.vhost_files(MATRIX, True, True)
        code, output = self.proxy(debug=False, vhosts=vhosts).validate()
        self.assertEqual(code, 0, output)

    def test_the_debug_line_ends_with_the_same_fields_and_holds_no_secret(self) -> None:
        target = f"/search?q=<script>&token={SECRET}".replace("<", "%3C")
        with self.proxy(debug=True, vhosts=self.fields) as proxy:
            proxy.send(Request(BLOG, target, headers=SECRET_HEADERS), "debug")
        (line,) = proxy.access_log()
        self.assertTrue(line.endswith(' "web-app-wordpress" "xss" "-"'), line)
        self.assertNotIn(SECRET, line)

    def test_no_client_makes_the_line_longer_than_docker_keeps(self) -> None:
        padding = "\x7f" * LONG
        requests_ = (
            Request(BLOG, "/" + "%7F" * (LONG // 3)),
            Request(BLOG, method="A" * LONG),
            Request(BLOG, protocol=f"HTTP/1.{'0' * LONG}1"),
            Request(BLOG, headers=(("Referer", padding),)),
            Request(BLOG, headers=(("Referer", f"{padding[:20000]}//x"),)),
            Request(BLOG, headers=(("Referer", LONG_REFERERS["route"]),)),
            Request(
                BLOG,
                "/" + "%7F" * 5000,
                headers=(("Referer", padding),),
                method="A" * 5000,
            ),
        )
        with self.proxy(debug=False, vhosts=self.fields) as proxy:
            for request in requests_:
                proxy.send(request, padding)
        lines = proxy.access_log()
        self.assertEqual(len(lines), len(requests_))
        for line in lines:
            with self.subTest(length=len(line)):
                self.assertLess(len(line), DOCKER_CUTS_AT)
                self.assertTrue(line.endswith('"web-app-wordpress" "-" "-"'))


if __name__ == "__main__":
    unittest.main()
