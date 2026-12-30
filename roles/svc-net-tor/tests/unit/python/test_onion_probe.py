from __future__ import annotations

import contextlib
import importlib.util
import pathlib
import subprocess
import tempfile
import unittest
import unittest.mock

from utils.networks.reachability import TOR, network

from . import PROJECT_ROOT

SUFFIX = network(TOR).suffix
ONION = f"mirror.node{SUFFIX}"
CLEARNET = "mirror.example.org"
SOCKS = "127.0.0.1:9050"
RETRIES = 3


def _load_probe():
    path = (
        PROJECT_ROOT
        / "roles"
        / "svc-net-tor"
        / "tests"
        / "e2e"
        / "cli"
        / "onion"
        / "probe.py"
    )
    spec = importlib.util.spec_from_file_location("onion_probe", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROBE = _load_probe()


class _FakeCurl:
    def __init__(self, *codes: str) -> None:
        self._codes = list(codes)
        self.calls: list[list[str]] = []
        self.sleeps: list[float] = []

    def run(self, argv, **_kwargs) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        code = self._codes.pop(0) if self._codes else "000"
        return subprocess.CompletedProcess(argv, 28 if code == "000" else 0, code)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def probe(self, domain: str) -> tuple[bool, str]:
        with (
            unittest.mock.patch.object(PROBE.subprocess, "run", side_effect=self.run),
            unittest.mock.patch.object(PROBE.time, "sleep", side_effect=self.sleep),
        ):
            return PROBE.probe(
                domain,
                onion_suffix=SUFFIX,
                socks=SOCKS,
                retries=RETRIES,
                sleep_seconds=0,
            )


class _RoutedCurl(_FakeCurl):
    def __init__(self, routes: dict[str, tuple[int, str]]) -> None:
        super().__init__()
        self._routes = routes

    def run(self, argv, **_kwargs) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        returncode, answer = self._routes.get(argv[-1], (28, "000 "))
        return subprocess.CompletedProcess(argv, returncode, answer)

    def urls(self) -> list[str]:
        return [call[-1] for call in self.calls]


SESSION = "wiki_session=started"


def _cookie_file(argv: list[str], flag: str) -> pathlib.Path | None:
    return pathlib.Path(argv[argv.index(flag) + 1]) if flag in argv else None


def _sends_session(argv: list[str]) -> bool:
    sent = _cookie_file(argv, "--cookie")
    if sent is None or not sent.is_file():
        return False
    jar = sent.read_text()  # nocheck: cache-read  probe-written cookie jar
    return SESSION in jar


def _save_session(argv: list[str]) -> None:
    saved = _cookie_file(argv, "--cookie-jar")
    if saved is not None:
        saved.write_text(SESSION)


class _SessionLoginCurl(_RoutedCurl):
    def __init__(self) -> None:
        super().__init__({})
        self.start = f"http://{ONION}/"
        self.login = f"http://{ONION}/index.php/Special:PluggableAuthLogin"
        self.idp = f"http://auth.node{SUFFIX}/realms/main/protocol/openid-connect/auth"

    def run(self, argv, **_kwargs) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        url = argv[-1]
        if url == self.start:
            _save_session(argv)
            return subprocess.CompletedProcess(argv, 0, f"302 {self.login}")
        if url == self.login:
            target = self.idp if _sends_session(argv) else self.start
            return subprocess.CompletedProcess(argv, 0, f"302 {target}")
        if url == self.idp:
            return subprocess.CompletedProcess(argv, 0, "200 ")
        return subprocess.CompletedProcess(argv, 28, "000 ")


class _CookieSpyCurl(_RoutedCurl):
    def __init__(self) -> None:
        super().__init__({})
        self.carried: list[bool] = []

    def run(self, argv, **_kwargs) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        self.carried.append(_sends_session(argv))
        _save_session(argv)
        return subprocess.CompletedProcess(argv, 0, "502 ")


def _proxy(argv: list[str]) -> str | None:
    if "--proxy" not in argv:
        return None
    return argv[argv.index("--proxy") + 1]


class TestOnionProbe(unittest.TestCase):
    def test_every_onion_attempt_asks_tor_for_a_new_circuit(self) -> None:
        curl = _FakeCurl()
        curl.probe(ONION)
        proxies = [_proxy(call) for call in curl.calls]
        self.assertNotIn(None, proxies, "an onion attempt must go through Tor")
        self.assertEqual(len(set(proxies)), len(proxies), proxies)

    def test_an_onion_no_attempt_reaches_fails_after_every_retry(self) -> None:
        curl = _FakeCurl()
        answered, code = curl.probe(ONION)
        self.assertFalse(answered)
        self.assertEqual(code, "000")
        self.assertEqual(len(curl.calls), RETRIES)
        self.assertEqual(len(curl.sleeps), RETRIES - 1)

    def test_an_answer_stops_the_retries(self) -> None:
        for answer in ("200", "302", "404"):
            with self.subTest(answer=answer):
                curl = _FakeCurl("000", answer, "200")
                answered, code = curl.probe(ONION)
                self.assertTrue(answered)
                self.assertEqual(code, answer)
                self.assertEqual(len(curl.calls), 2)

    def test_a_server_error_is_retried_and_reported(self) -> None:
        curl = _FakeCurl("502", "503", "500")
        answered, code = curl.probe(ONION)
        self.assertFalse(answered)
        self.assertEqual(code, "500")
        self.assertEqual(len(curl.calls), RETRIES)

    def test_a_clearnet_domain_is_fetched_directly_over_https(self) -> None:
        curl = _FakeCurl("200")
        answered, _ = curl.probe(CLEARNET)
        self.assertTrue(answered)
        (argv,) = curl.calls
        self.assertIsNone(_proxy(argv), argv)
        self.assertEqual(argv[-1], f"https://{CLEARNET}/")
        self.assertIn("--location", argv)

    def test_a_status_with_a_failed_curl_is_no_answer(self) -> None:
        curl = _RoutedCurl({f"https://{CLEARNET}/": (28, "302 ")})
        answered, code = curl.probe(CLEARNET)
        self.assertFalse(answered)
        self.assertEqual(code, "302")
        self.assertEqual(len(curl.calls), RETRIES)


class TestWildcardVhostProbe(unittest.TestCase):
    def test_the_wildcard_vhost_counts_by_its_own_answer(self) -> None:
        probed = f"http://probe.user.blog.node{SUFFIX}/"
        curl = _RoutedCurl({probed: (0, "302 http://unresolvable.example/")})
        answered, code = curl.probe(f"*.user.blog.node{SUFFIX}")
        self.assertTrue(answered)
        self.assertEqual(code, "302")
        self.assertEqual(curl.urls(), [probed])
        self.assertNotIn("--location", curl.calls[0])


class TestOnionProbeFollowsOnlyInsideTheOnionNetwork(unittest.TestCase):
    def test_a_redirect_on_the_onion_host_is_followed(self) -> None:
        curl = _RoutedCurl(
            {
                f"http://{ONION}/": (0, f"302 http://{ONION}/login"),
                f"http://{ONION}/login": (0, "200 "),
            }
        )
        answered, code = curl.probe(ONION)
        self.assertTrue(answered)
        self.assertEqual(code, "200")
        self.assertEqual(curl.urls(), [f"http://{ONION}/", f"http://{ONION}/login"])
        self.assertTrue(all("--location" not in call for call in curl.calls))

    def test_a_handover_out_of_the_onion_network_is_the_answer(self) -> None:
        curl = _RoutedCurl({f"http://{ONION}/": (0, f"302 https://{CLEARNET}/")})
        answered, code = curl.probe(ONION)
        self.assertTrue(answered)
        self.assertEqual(code, f"302 -> handover {CLEARNET}")
        self.assertEqual(curl.urls(), [f"http://{ONION}/"])

    def test_a_redirect_on_the_onion_host_to_a_bad_gateway_fails(self) -> None:
        curl = _RoutedCurl(
            {
                f"http://{ONION}/": (0, f"302 http://{ONION}/broken"),
                f"http://{ONION}/broken": (0, "502 "),
            }
        )
        answered, code = curl.probe(ONION)
        self.assertFalse(answered)
        self.assertEqual(code, "502")

    def test_an_endless_redirect_on_the_onion_host_fails(self) -> None:
        curl = _RoutedCurl({f"http://{ONION}/": (0, f"302 http://{ONION}/")})
        answered, _ = curl.probe(ONION)
        self.assertFalse(answered)
        self.assertEqual(len(curl.calls), RETRIES * (PROBE._ONION_REDIRECT_HOPS + 1))

    def test_a_login_kept_in_the_session_reaches_the_onion_idp(self) -> None:
        curl = _SessionLoginCurl()
        answered, code = curl.probe(ONION)
        self.assertTrue(answered, curl.urls())
        self.assertEqual(code, "200")
        self.assertEqual(curl.urls(), [curl.start, curl.login, curl.idp])


class TestOnionProbeCookieJarIsFresh(unittest.TestCase):
    def _probe_two_domains(self) -> _CookieSpyCurl:
        curl = _CookieSpyCurl()
        curl.probe(ONION)
        curl.probe(f"wiki.node{SUFFIX}")
        self.assertEqual(len(curl.carried), 2 * RETRIES)
        return curl

    def test_every_attempt_starts_without_an_earlier_session(self) -> None:
        curl = self._probe_two_domains()
        self.assertFalse(any(curl.carried), curl.carried)

    def test_negative_control_a_shared_jar_carries_the_session_on(self) -> None:
        with (
            tempfile.TemporaryDirectory() as shared,
            unittest.mock.patch.object(
                PROBE.tempfile,
                "TemporaryDirectory",
                return_value=contextlib.nullcontext(shared),
            ),
        ):
            curl = self._probe_two_domains()
        self.assertFalse(curl.carried[0])
        self.assertTrue(all(curl.carried[1:]), curl.carried)


if __name__ == "__main__":
    unittest.main()
