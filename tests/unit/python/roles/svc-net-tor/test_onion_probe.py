from __future__ import annotations

import importlib.util
import subprocess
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
        PROJECT_ROOT / "roles" / "svc-net-tor" / "files" / "test" / "onion" / "probe.py"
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


if __name__ == "__main__":
    unittest.main()
