from __future__ import annotations

import base64
import http.client
import importlib.util
import io
import os
import types
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from utils.networks.reachability import TOR, network

from . import PROJECT_ROOT
from ._tokens import ISSUER, JWKS_URL, NOW, Realm, claims

MODULE_PATH = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python/oidc.py"
ONION_SUFFIX = network(TOR).suffix

PROXY_ENVIRONMENT = {
    "http_proxy": "socks5h://127.0.0.1:9050",
    "https_proxy": "socks5h://127.0.0.1:9050",
    "HTTP_PROXY": "socks5h://127.0.0.1:9050",
    "HTTPS_PROXY": "socks5h://127.0.0.1:9050",
    "no_proxy": "",
    "NO_PROXY": "",
}


def load_oidc():
    """
    Returns:
        A fresh copy of the module, built against the current environment.
    """
    spec = importlib.util.spec_from_file_location("adapter_oidc", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


oidc = load_oidc()

AUDIENCE = "mcp-adapter"
CLIENT = "agent-broker"
AGENTS = {"agent-asst0biber": "asst0biber"}


class Clock:
    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class KeySet:
    """
    Args:
        realms: the realm whose key each successive read publishes.
    """

    def __init__(self, *realms: Realm) -> None:
        self.realms = list(realms)
        self.reads = 0

    def __call__(self, url: str) -> dict:
        assert url == JWKS_URL
        realm = self.realms[min(self.reads, len(self.realms) - 1)]
        self.reads += 1
        return realm.jwks()


class Outage:
    def __init__(self, realm: Realm) -> None:
        self.realm = realm
        self.down = False
        self.reads = 0

    def __call__(self, url: str) -> dict:
        self.reads += 1
        if self.down:
            raise oidc.UnavailableError(f"{url} unreachable")
        return self.realm.jwks()


def verifier(keys, clock: Clock | None = None, agents=None):
    return oidc.Verifier(
        ISSUER,
        JWKS_URL,
        AUDIENCE,
        [CLIENT],
        AGENTS if agents is None else agents,
        fetch=keys,
        clock=clock or Clock(),
    )


class TestVerify(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.realm = Realm()

    def refused(self, token: str) -> bool:
        try:
            verifier(KeySet(self.realm)).verify(token)
        except oidc.RefusedError:
            return True
        return False

    def test_a_valid_keycloak_token_is_accepted(self) -> None:
        token = self.realm.token(claims(AUDIENCE, CLIENT))
        verified = verifier(KeySet(self.realm)).verify(token)
        self.assertEqual("biber", verified["preferred_username"])

    def test_each_invalid_token_is_refused(self) -> None:
        valid = claims(AUDIENCE, CLIENT)
        foreign = Realm(kid=self.realm.kid)
        cases = {
            "bad signature": foreign.token(valid),
            "alg none": self.realm.token(
                valid, header={"alg": "none", "kid": self.realm.kid}, signer="none"
            ),
            "HS256 with the public key": self.realm.token(
                valid, header={"alg": "HS256", "kid": self.realm.kid}, signer="hmac"
            ),
            "foreign issuer": self.realm.token(
                claims(AUDIENCE, CLIENT, iss="https://evil.example/realms/x")
            ),
            "missing audience": self.realm.token(claims("agent-broker", CLIENT)),
            "expired": self.realm.token(claims(AUDIENCE, CLIENT, exp=NOW - 31)),
            "not yet valid": self.realm.token(claims(AUDIENCE, CLIENT, nbf=NOW + 31)),
            "issued in the future": self.realm.token(
                claims(AUDIENCE, CLIENT, iat=NOW + 31)
            ),
            "typ ID": self.realm.token(claims(AUDIENCE, CLIENT, typ="ID")),
            "azp outside the list": self.realm.token(claims(AUDIENCE, "flowise")),
            "not a token": "static-bearer",
        }
        for name, token in cases.items():
            with self.subTest(case=name):
                self.assertTrue(self.refused(token))

    def test_the_leeway_admits_a_token_just_past_its_expiry(self) -> None:
        self.assertFalse(
            self.refused(self.realm.token(claims(AUDIENCE, CLIENT, exp=NOW - 29)))
        )

    def test_the_audience_check_catches_a_verifier_without_it(self) -> None:
        token = self.realm.token(claims("agent-broker", CLIENT))
        self.assertTrue(self.refused(token))
        without = {k: v for k, v in oidc.CLAIM_CHECKS.items() if k != "audience"}
        with patch.object(oidc, "CLAIM_CHECKS", without):
            self.assertFalse(
                self.refused(token),
                "the missing-audience case would pass a verifier without the check",
            )


class TestAgentBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.realm = Realm()

    def refused(self, token: str, agents=None) -> bool:
        try:
            verifier(KeySet(self.realm), agents=agents).verify(token)
        except oidc.RefusedError:
            return True
        return False

    def agent_token(self, client="agent-asst0biber", **overrides) -> str:
        values = {
            "username": "asst0biber",
            "owner": "uid=biber,ou=users,dc=example",
            **overrides,
        }
        return self.realm.token(claims(AUDIENCE, client, **values))

    def test_an_agent_client_speaks_only_for_its_account(self) -> None:
        self.assertFalse(self.refused(self.agent_token()))
        self.assertTrue(self.refused(self.agent_token(username="asst0admin")))
        self.assertTrue(self.refused(self.agent_token(owner=None)))

    def test_the_binding_check_catches_a_verifier_without_it(self) -> None:
        foreign = self.agent_token(username="asst0admin")
        with patch.object(oidc, "agent_binding_holds", lambda _account, _claims: True):
            self.assertFalse(
                self.refused(foreign),
                "an agent token for another account would pass without the binding",
            )

    def test_an_unlisted_agent_prefixed_client_is_refused(self) -> None:
        mallory = self.agent_token(client="agent-mallory", username="mallory")
        self.assertTrue(self.refused(mallory))
        self.assertFalse(
            self.refused(mallory, agents={"agent-mallory": "mallory"}),
            "the refusal must come from the explicit agent list, not the name",
        )

    def test_the_broker_client_is_a_caller_not_an_agent(self) -> None:
        checker = verifier(KeySet(self.realm))
        self.assertFalse(checker.is_agent(CLIENT))
        self.assertEqual(
            "biber",
            checker.verify(self.realm.token(claims(AUDIENCE, CLIENT)))[
                "preferred_username"
            ],
        )

    def test_a_client_listed_as_caller_and_agent_refuses_to_start(self) -> None:
        with self.assertRaises(ValueError):
            verifier(KeySet(self.realm), agents={CLIENT: "broker"})


class TestGroups(unittest.TestCase):
    def test_a_group_is_held_only_when_the_token_lists_it(self) -> None:
        group = "/roles/web-app-gitea/mcp"
        self.assertTrue(oidc.holds_group({"groups": [group]}, group, "groups"))
        self.assertFalse(
            oidc.holds_group({"groups": ["/roles/web-app-gitea"]}, group, "groups")
        )
        self.assertFalse(oidc.holds_group({"groups": group}, group, "groups"))
        self.assertFalse(oidc.holds_group({}, group, "groups"))


class TestKeyRotation(unittest.TestCase):
    def test_an_unknown_kid_refetches_once(self) -> None:
        old, new = Realm(), Realm()
        keys = KeySet(old, new)
        clock = Clock()
        checker = verifier(keys, clock)
        checker.verify(old.token(claims(AUDIENCE, CLIENT)))
        clock.now += 60
        token = new.token(claims(AUDIENCE, CLIENT, exp=clock.now + 300))
        self.assertEqual("biber", checker.verify(token)["preferred_username"])
        self.assertEqual(2, keys.reads)

    def test_unknown_kids_refetch_at_most_once_per_interval(self) -> None:
        realm, stranger = Realm(), Realm()
        keys = KeySet(realm)
        clock = Clock()
        checker = verifier(keys, clock)
        checker.verify(realm.token(claims(AUDIENCE, CLIENT)))
        clock.now += 31
        for _ in range(5):
            with self.assertRaises(oidc.RefusedError):
                checker.verify(stranger.token(claims(AUDIENCE, CLIENT, exp=NOW + 600)))
        self.assertEqual(2, keys.reads)

    def test_the_key_set_is_cached_between_tokens(self) -> None:
        realm = Realm()
        keys = KeySet(realm)
        checker = verifier(keys)
        for _ in range(3):
            checker.verify(realm.token(claims(AUDIENCE, CLIENT)))
        self.assertEqual(1, keys.reads)

    def test_cached_keys_serve_through_a_keycloak_outage(self) -> None:
        realm = Realm()
        keys = Outage(realm)
        clock = Clock()
        checker = verifier(keys, clock)
        checker.verify(realm.token(claims(AUDIENCE, CLIENT)))
        keys.down = True
        clock.now += oidc.JWKS_TTL_SECONDS + 1
        for _ in range(3):
            token = realm.token(claims(AUDIENCE, CLIENT, exp=clock.now + 60))
            self.assertEqual("biber", checker.verify(token)["preferred_username"])
        self.assertEqual(
            2, keys.reads, "a failed refresh is retried at most once per interval"
        )

    def test_cached_keys_stop_serving_at_their_maximum_age(self) -> None:
        realm = Realm()
        keys = Outage(realm)
        clock = Clock()
        checker = verifier(keys, clock)
        checker.verify(realm.token(claims(AUDIENCE, CLIENT)))
        keys.down = True
        clock.now += oidc.KEYS_MAX_AGE_SECONDS - 1
        young = realm.token(claims(AUDIENCE, CLIENT, exp=clock.now + 60))
        self.assertEqual("biber", checker.verify(young)["preferred_username"])
        clock.now += 1
        old = realm.token(claims(AUDIENCE, CLIENT, exp=clock.now + 60))
        with self.assertRaises(oidc.UnavailableError):
            checker.verify(old)

    def test_a_deeply_nested_header_is_refused_not_a_crash(self) -> None:
        realm = Realm()
        token = realm.token(claims(AUDIENCE, CLIENT))
        nested = base64.urlsafe_b64encode(("[" * 100000).encode()).decode()
        forged = ".".join([nested.rstrip("="), *token.split(".")[1:]])
        with self.assertRaises(oidc.RefusedError):
            verifier(KeySet(realm)).verify(forged)

    def test_a_malformed_key_set_is_unavailable_not_a_crash(self) -> None:
        realm = Realm()
        token = realm.token(claims(AUDIENCE, CLIENT))
        published = realm.jwks()["keys"][0]
        cases = {
            "a list body": [published],
            "a key without n": {
                "keys": [{k: v for k, v in published.items() if k != "n"}]
            },
            "bad base64": {"keys": [{**published, "n": "!!!"}]},
            "a key that is no object": {"keys": ["key"]},
        }
        for name, body in cases.items():
            with self.subTest(case=name), self.assertRaises(oidc.UnavailableError):
                verifier(lambda _url, body=body: body).verify(token)

    def test_a_malformed_refresh_keeps_the_cached_keys(self) -> None:
        realm = Realm()
        bodies = [realm.jwks(), [{"broken": True}]]
        clock = Clock()
        checker = verifier(
            lambda _url: bodies.pop(0) if len(bodies) > 1 else bodies[0], clock
        )
        checker.verify(realm.token(claims(AUDIENCE, CLIENT)))
        clock.now += oidc.JWKS_TTL_SECONDS + 1
        token = realm.token(claims(AUDIENCE, CLIENT, exp=clock.now + 60))
        self.assertEqual("biber", checker.verify(token)["preferred_username"])

    def test_without_cached_keys_an_outage_is_unavailable(self) -> None:
        realm = Realm()
        keys = Outage(realm)
        keys.down = True
        checker = verifier(keys)
        for _ in range(2):
            with self.assertRaises(oidc.UnavailableError):
                checker.verify(realm.token(claims(AUDIENCE, CLIENT)))
        self.assertEqual(1, keys.reads)


class TestEnvironment(unittest.TestCase):
    def test_an_azp_that_is_no_list_refuses_to_start(self) -> None:
        environ = {
            "ADAPTER_OIDC_ISSUER": ISSUER,
            "ADAPTER_OIDC_JWKS_URL": JWKS_URL,
            "ADAPTER_OIDC_AUDIENCE": AUDIENCE,
            "ADAPTER_OIDC_AZP": '"agent-broker"',
            "ADAPTER_OIDC_AGENTS": "{}",
            "ADAPTER_OIDC_ONION_SUFFIX": ONION_SUFFIX,
        }
        with self.assertRaises(ValueError):
            oidc.from_environment(environ, "ADAPTER_OIDC")

    def test_agents_that_are_no_mapping_refuse_to_start(self) -> None:
        environ = {
            "ADAPTER_OIDC_ISSUER": ISSUER,
            "ADAPTER_OIDC_JWKS_URL": JWKS_URL,
            "ADAPTER_OIDC_AUDIENCE": AUDIENCE,
            "ADAPTER_OIDC_AZP": '["agent-broker"]',
            "ADAPTER_OIDC_AGENTS": '["agent-asst0biber"]',
            "ADAPTER_OIDC_ONION_SUFFIX": ONION_SUFFIX,
        }
        with self.assertRaises(ValueError):
            oidc.from_environment(environ, "ADAPTER_OIDC")

    def test_an_empty_onion_suffix_refuses_to_start(self) -> None:
        environ = {
            "ADAPTER_OIDC_ISSUER": ISSUER,
            "ADAPTER_OIDC_JWKS_URL": JWKS_URL,
            "ADAPTER_OIDC_AUDIENCE": AUDIENCE,
            "ADAPTER_OIDC_AZP": '["agent-broker"]',
            "ADAPTER_OIDC_AGENTS": "{}",
            "ADAPTER_OIDC_ONION_SUFFIX": "",
        }
        with self.assertRaises(ValueError):
            oidc.from_environment(environ, "ADAPTER_OIDC")

    def test_an_empty_issuer_refuses_to_start(self) -> None:
        with self.assertRaises(ValueError):
            oidc.Verifier("", JWKS_URL, AUDIENCE, [CLIENT], fetch=lambda _url: {})


class Opener:
    """
    Args:
        failure: what ``open`` raises.
    """

    def __init__(self, failure: BaseException) -> None:
        self.failure = failure
        self.opened = 0

    def open(self, _request, timeout):
        self.opened += 1
        raise self.failure


class Serving:
    """
    Args:
        body: the bytes every response carries.
    """

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.urls: list[str] = []

    def open(self, request, timeout):
        self.urls.append(request.full_url)
        return io.BytesIO(self.body)


class Response(io.BytesIO):
    code = 200
    msg = "OK"

    def info(self) -> dict:
        return {}


ONION_JWKS_URL = (
    "http://keycloakexample.onion/realms/main/protocol/openid-connect/certs"
)


class TestFetch(unittest.TestCase):
    def test_a_plain_http_key_set_url_is_never_fetched(self) -> None:
        for url in (
            JWKS_URL.replace("https://", "http://"),
            "http://keycloak.onion.example.com/certs",
            "ftp://keycloakexample.onion/certs",
        ):
            with self.subTest(url=url):
                opener = Opener(AssertionError("fetched"))
                with self.assertRaises(oidc.UnavailableError):
                    oidc.fetch_jwks(url, opener, onion_suffix=ONION_SUFFIX)
                self.assertEqual(0, opener.opened)

    def test_negative_control_a_plain_http_onion_key_set_is_fetched(self) -> None:
        opener = Serving(b'{"keys": []}')
        self.assertEqual(
            {"keys": []},
            oidc.fetch_jwks(ONION_JWKS_URL, opener, onion_suffix=ONION_SUFFIX),
        )
        self.assertEqual([ONION_JWKS_URL], opener.urls)

    def test_an_empty_onion_suffix_admits_no_plain_http_host(self) -> None:
        self.assertFalse(oidc.transport_secured(ONION_JWKS_URL, ""))
        self.assertFalse(oidc.transport_secured("http://x/c", ""))

    def test_a_broken_response_is_unavailable_not_a_crash(self) -> None:
        for failure in (
            http.client.RemoteDisconnected("closed"),
            http.client.IncompleteRead(b""),
        ):
            with (
                self.subTest(failure=type(failure).__name__),
                self.assertRaises(oidc.UnavailableError),
            ):
                oidc.fetch_jwks(JWKS_URL, Opener(failure), onion_suffix=ONION_SUFFIX)

    def test_a_redirect_is_refused(self) -> None:
        request = types.SimpleNamespace(full_url=JWKS_URL)
        for target in ("https://evil.example/certs", ONION_JWKS_URL, "http://x/c"):
            with (
                self.subTest(target=target),
                self.assertRaises(urllib.error.HTTPError),
            ):
                oidc._NoRedirect().redirect_request(
                    request, None, 302, "Found", {}, target
                )
        self.assertIn(
            oidc._NoRedirect,
            [type(handler) for handler in oidc.JWKS_OPENER.handlers],
        )

    def test_a_proxy_in_the_environment_does_not_route_the_fetch(self) -> None:
        with (
            patch.dict(os.environ, PROXY_ENVIRONMENT),
            patch.object(
                urllib.request.HTTPHandler,
                "http_open",
                return_value=Response(b'{"keys": []}'),
            ),
        ):
            fresh = load_oidc()
            self.assertEqual(
                {"keys": []},
                fresh.fetch_jwks(ONION_JWKS_URL, onion_suffix=ONION_SUFFIX),
            )

    def test_negative_control_an_opener_honouring_the_proxy_fails(self) -> None:
        with (
            patch.dict(os.environ, PROXY_ENVIRONMENT),
            patch.object(
                urllib.request.HTTPHandler,
                "http_open",
                return_value=Response(b'{"keys": []}'),
            ),
        ):
            fresh = load_oidc()
            proxied = urllib.request.build_opener(fresh._NoRedirect)
            with self.assertRaises(fresh.UnavailableError):
                fresh.fetch_jwks(ONION_JWKS_URL, proxied, onion_suffix=ONION_SUFFIX)

    def test_a_key_below_the_minimum_size_is_left_out(self) -> None:
        weak = {
            "kty": "RSA",
            "kid": "weak",
            "n": base64.urlsafe_b64encode((2**1023 + 1).to_bytes(128, "big"))
            .rstrip(b"=")
            .decode(),
            "e": "AQAB",
        }
        self.assertEqual({}, oidc.signing_keys({"keys": [weak]}))

    def test_negative_control_a_full_size_key_is_kept(self) -> None:
        realm = Realm()
        self.assertEqual([realm.kid], list(oidc.signing_keys(realm.jwks())))


if __name__ == "__main__":
    unittest.main()
