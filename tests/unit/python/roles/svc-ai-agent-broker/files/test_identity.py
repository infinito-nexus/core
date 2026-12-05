from __future__ import annotations

import importlib.util
import sys
import unittest

from . import PROJECT_ROOT

ADAPTER_PYTHON = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/files/python"
BROKER_PYTHON = PROJECT_ROOT / "roles/svc-ai-agent-broker/files/python"
TOKENS = PROJECT_ROOT / "tests/unit/python/roles/svc-ai-mcp-adapter/files/_tokens.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


oidc = _load("oidc", ADAPTER_PYTHON / "oidc.py")
identity = _load("broker_identity", BROKER_PYTHON / "identity.py")
tokens = _load("broker_test_tokens", TOKENS)

AUDIENCE = "agent-broker"
OPENWEBUI = "openwebui-web"
GROUP = "/roles/svc-ai-agent-broker/agent-assistant"


class TestCaller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.realm = tokens.Realm()

    def verifier(self, agents=None):
        return oidc.Verifier(
            tokens.ISSUER,
            tokens.JWKS_URL,
            AUDIENCE,
            [OPENWEBUI],
            agents,
            fetch=lambda _url: self.realm.jwks(),
            clock=lambda: tokens.NOW,
        )

    def token(self, audience=AUDIENCE, **overrides):
        return self.realm.token(tokens.claims(audience, OPENWEBUI, **overrides))

    def test_the_caller_comes_from_the_token_never_a_header(self):
        headers = {
            "Authorization": f"Bearer {self.token()}",
            "X-OpenWebUI-User-Id": "administrator-id",
            "X-OpenWebUI-User-Email": "administrator@example.org",
        }
        self.assertEqual("biber", identity.caller(headers, self.verifier()).username)

    def test_a_request_without_a_valid_token_is_refused_whatever_its_headers(self):
        named = {
            "X-OpenWebUI-User-Id": "administrator-id",
            "X-OpenWebUI-User-Email": "administrator@example.org",
        }
        cases = {
            "no token": {},
            "static broker key": {
                "Authorization": "Bearer 0123456789abcdef0123456789abcdef"
            },
            "token for the adapter": {
                "Authorization": f"Bearer {self.token('mcp-adapter')}"
            },
            "token without a username": {
                "Authorization": f"Bearer {self.token(preferred_username=None)}"
            },
        }
        for name, headers in cases.items():
            with self.subTest(case=name), self.assertRaises(oidc.RefusedError):
                identity.caller({**named, **headers}, self.verifier())

    def test_the_profile_group_comes_from_the_token(self):
        member = identity.caller(
            {"Authorization": f"Bearer {self.token(groups=[GROUP])}"}, self.verifier()
        )
        outsider = identity.caller(
            {"Authorization": f"Bearer {self.token()}"}, self.verifier()
        )
        self.assertTrue(member.holds(GROUP, "groups"))
        self.assertFalse(outsider.holds(GROUP, "groups"))

    def test_only_a_listed_agent_client_is_an_agent(self):
        token = self.realm.token(
            tokens.claims(
                AUDIENCE,
                "agent-asst0biber",
                username="asst0biber",
                owner="uid=biber,ou=users,dc=example",
            )
        )
        listed = self.verifier({"agent-asst0biber": "asst0biber"})
        caller = identity.caller({"Authorization": f"Bearer {token}"}, listed)
        self.assertTrue(caller.is_agent)
        with self.assertRaises(oidc.RefusedError):
            identity.caller({"Authorization": f"Bearer {token}"}, self.verifier())
        self.assertFalse(
            identity.caller(
                {"Authorization": f"Bearer {self.token()}"}, listed
            ).is_agent
        )


LEGACY = "3f2b8c1e-9a4d-4e7b-8c21-5d6f7a8b9c0d"
SUBJECT = "6b1e2f3a-0c4d-4e5f-9a8b-7c6d5e4f3a2b"
OWN = f"sub:{SUBJECT}"
GROUP = "/roles/svc-ai-agent-broker/agent-assistant"
ALIASES = {"Biber@Example.org": LEGACY}


def a_caller(email="biber@example.org", verified=True, groups=(GROUP,)):
    return identity.Caller(
        username="biber",
        subject=SUBJECT,
        client=OPENWEBUI,
        agent=False,
        claims={
            "email": email,
            "email_verified": verified,
            "preferred_username": "biber",
            "sub": SUBJECT,
            "groups": list(groups),
        },
    )


def never(_key):
    return False


class TestOwnerKey(unittest.TestCase):
    def test_a_caller_without_an_alias_owns_by_subject_not_username(self):
        self.assertEqual(OWN, identity.owner_key(a_caller(), {}, never))

    def test_a_verified_listed_address_adopts_the_legacy_agents_in_any_case(self):
        self.assertEqual(LEGACY, identity.owner_key(a_caller(), ALIASES, never))

    def test_an_unverified_address_adopts_nothing(self):
        for verified in (False, None, "true"):
            with self.subTest(email_verified=verified):
                self.assertEqual(
                    OWN, identity.owner_key(a_caller(verified=verified), ALIASES, never)
                )

    def test_the_alias_follows_the_token_address_only(self):
        self.assertEqual(
            OWN, identity.owner_key(a_caller("mallory@example.org"), ALIASES, never)
        )

    def test_agents_under_both_keys_are_a_conflict_not_a_duplicate(self):
        with self.assertRaises(identity.OwnerConflictError):
            identity.owner_key(a_caller(), ALIASES, lambda key: key in (OWN, LEGACY))

    def test_agents_under_one_key_stay_with_that_key(self):
        for existing in (OWN, LEGACY):
            with self.subTest(existing=existing):
                self.assertEqual(
                    existing,
                    identity.owner_key(a_caller(), ALIASES, {existing}.__contains__),
                )

    def test_a_caller_without_the_group_is_refused_before_any_conflict(self):
        with self.assertRaises(identity.NotEntitledError) as refusal:
            identity.entitled_owner(
                a_caller(groups=()), GROUP, "groups", ALIASES, lambda key: key == OWN
            )
        self.assertEqual([OWN, LEGACY], refusal.exception.owners)
        self.assertNotIn(LEGACY, str(refusal.exception))

    def test_a_caller_without_an_alias_stops_only_its_subject_agents(self):
        with self.assertRaises(identity.NotEntitledError) as refusal:
            identity.entitled_owner(a_caller(groups=()), GROUP, "groups", {}, never)
        self.assertEqual([OWN], refusal.exception.owners)

    def test_the_group_check_order_catches_a_conflict_first(self):
        with self.assertRaises(identity.OwnerConflictError):
            identity.entitled_owner(
                a_caller(), GROUP, "groups", ALIASES, lambda key: key in (OWN, LEGACY)
            )

    def test_a_token_without_subject_is_refused(self):
        realm = tokens.Realm()
        checker = oidc.Verifier(
            tokens.ISSUER,
            tokens.JWKS_URL,
            AUDIENCE,
            [OPENWEBUI],
            fetch=lambda _url: realm.jwks(),
            clock=lambda: tokens.NOW,
        )
        token = realm.token(tokens.claims(AUDIENCE, OPENWEBUI, sub=None))
        with self.assertRaises(oidc.RefusedError):
            identity.caller({"Authorization": f"Bearer {token}"}, checker)

    def test_unadopted_legacy_owners_are_reported_subject_keys_never(self):
        other = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
        self.assertEqual([other], identity.unadopted([OWN, LEGACY, other], ALIASES))
        self.assertEqual([], identity.unadopted([OWN, "biber"], {}))


class TestKeySet(unittest.TestCase):
    def test_a_malformed_key_set_reaches_the_broker_as_unavailable(self):
        realm = tokens.Realm()
        broken = oidc.Verifier(
            tokens.ISSUER,
            tokens.JWKS_URL,
            AUDIENCE,
            [OPENWEBUI],
            fetch=lambda _url: [{"kty": "RSA"}],
            clock=lambda: tokens.NOW,
        )
        token = realm.token(tokens.claims(AUDIENCE, OPENWEBUI))
        with self.assertRaises(oidc.UnavailableError):
            identity.caller({"Authorization": f"Bearer {token}"}, broken)


if __name__ == "__main__":
    unittest.main()
