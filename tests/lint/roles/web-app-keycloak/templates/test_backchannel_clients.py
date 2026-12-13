from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.templates.test_backchannel_clients"
)
BACKCHANNEL_LOGOUT_URL = _unit.BACKCHANNEL_LOGOUT_URL
CONTEXT = _unit.CONTEXT
LOGOUT_GATE = _unit.LOGOUT_GATE
MATRIX = _unit.MATRIX
OPENCLOUD = _unit.OPENCLOUD
OPENPOST = _unit.OPENPOST
UPSTREAM_BACKCHANNEL_ENDPOINTS = _unit.UPSTREAM_BACKCHANNEL_ENDPOINTS
XWIKI = _unit.XWIKI
backchannel_findings = _unit.backchannel_findings
canonical_origin = _unit.canonical_origin
claim_findings = _unit.claim_findings
credential_findings = _unit.credential_findings
endpoint_findings = _unit.endpoint_findings
foreign_app_scopes = _unit.foreign_app_scopes
gated = _unit.gated
logout_gate_url = _unit.logout_gate_url
onion_sibling = _unit.onion_sibling
primary_domain_key = _unit.primary_domain_key
render_fragment = _unit.render_fragment
role_client_readers = _unit.role_client_readers
role_config = _unit.role_config
shared_client = _unit.shared_client
shared_client_id_reads = _unit.shared_client_id_reads
unread_client_keys = _unit.unread_client_keys

CLIENT_TEMPLATES = sorted(
    PROJECT_ROOT.glob("roles/*/templates/keycloak/clients.json.j2")
)
CLIENT_ID_CONSUMERS = (
    "roles/*/templates/**/*.j2",
    "roles/*/vars/*.yml",
    "roles/*/tasks/**/*.yml",
    f"roles/*/{ROLE_FILE_META_FORMS}",
)
CLIENT_ID_LOOKUP = re.compile(
    r"lookup\(\s*'config'\s*,\s*[^,()]+,\s*'services\.sso\.oidc\.clients\.\w+'\s*"
    r"(?P<tail>[,)])(?P<fallback>\s*\|\s*default\b)?"
)


def client_id_consumers() -> dict[str, str]:
    sources = {}
    for pattern in CLIENT_ID_CONSUMERS:
        for path in PROJECT_ROOT.glob(pattern):
            source = read_text(str(path))
            if CLIENT_ID_LOOKUP.search(source):
                sources[str(path.relative_to(PROJECT_ROOT))] = source
    return sources


def silent_client_fallbacks(sources: dict[str, str]) -> list[str]:
    """Return every per-app client id lookup that would not fail on a missing entry.

    Args:
        sources: role files keyed by their path.
    """
    return [
        f"{path}: {match.group(0)}"
        for path, source in sources.items()
        for match in CLIENT_ID_LOOKUP.finditer(source)
        if match.group("tail") == "," or match.group("fallback")
    ]


class TestBackchannelClients(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.clients = {
            template: render_fragment(template) for template in CLIENT_TEMPLATES
        }
        cls.backchannel = [
            client
            for clients in cls.clients.values()
            for client in clients
            if BACKCHANNEL_LOGOUT_URL in client["attributes"]
        ]

    def test_matrix_ships_a_backchannel_client(self) -> None:
        templates = {
            template.parts[-4]
            for template, clients in self.clients.items()
            if any(BACKCHANNEL_LOGOUT_URL in c["attributes"] for c in clients)
        }
        self.assertIn("web-app-matrix", templates)

    def test_every_backchannel_client_is_safe_and_reaches_every_network(self) -> None:
        self.assertTrue(self.backchannel)
        for client in self.backchannel:
            with self.subTest(client=client["clientId"]):
                self.assertEqual(backchannel_findings(client), [])

    def test_no_client_of_an_application_runs_a_service_account(self) -> None:
        for clients in self.clients.values():
            for client in clients:
                with self.subTest(client=client["clientId"]):
                    self.assertIs(client["serviceAccountsEnabled"], False)

    def test_a_backchannel_client_is_public_or_reuses_the_shared_secret(self) -> None:
        for client in self.backchannel:
            with self.subTest(client=client["clientId"]):
                self.assertEqual(credential_findings(client), [])

    def test_a_secret_on_a_public_client_or_a_new_secret_fails_the_check(
        self,
    ) -> None:
        self.assertEqual(
            credential_findings({"publicClient": True, "secret": "another"}),
            ["the public client carries a secret"],
        )
        self.assertEqual(
            credential_findings({"publicClient": False, "secret": "another"}),
            ["the confidential client does not reuse the shared secret"],
        )

    def test_every_backchannel_client_logs_out_on_its_upstream_endpoint(self) -> None:
        for template, clients in self.clients.items():
            role = template.parts[-4]
            for client in clients:
                if BACKCHANNEL_LOGOUT_URL not in client["attributes"]:
                    continue
                with self.subTest(role=role):
                    self.assertIn(role, UPSTREAM_BACKCHANNEL_ENDPOINTS)
                    self.assertEqual(
                        endpoint_findings(
                            role, client["attributes"][BACKCHANNEL_LOGOUT_URL]
                        ),
                        [],
                    )

    def test_every_gated_client_sends_its_logout_tokens_through_the_gate(
        self,
    ) -> None:
        gated_clients = {
            template.parts[-4]: client
            for template, clients in self.clients.items()
            for client in clients
            if BACKCHANNEL_LOGOUT_URL in client["attributes"]
            and gated(template.parts[-4])
        }
        self.assertIn(XWIKI, gated_clients)
        for role, client in gated_clients.items():
            with self.subTest(role=role):
                self.assertEqual(
                    client["clientId"],
                    role_config(role, "services.sso.oidc.clients.web"),
                )
                self.assertEqual(
                    client["attributes"][BACKCHANNEL_LOGOUT_URL], logout_gate_url(role)
                )

    def test_a_gated_role_signs_in_with_its_own_client_only(self) -> None:
        roles = [
            template.parts[-4]
            for template, clients in self.clients.items()
            if any(BACKCHANNEL_LOGOUT_URL in c["attributes"] for c in clients)
            and gated(template.parts[-4])
        ]
        self.assertIn(XWIKI, roles)
        for role in roles:
            with self.subTest(role=role):
                self.assertEqual(shared_client_id_reads(role_client_readers(role)), [])

    def test_a_gated_role_that_keeps_the_shared_client_id_is_caught(self) -> None:
        path = f"roles/web-app-x/{ROLE_FILE_VARS_MAIN}"
        sources = {path: 'X_ID: "{{ OIDC.CLIENT.ID }}"'}
        self.assertEqual(shared_client_id_reads(sources), [f"{path}: OIDC.CLIENT.ID"])

    def test_a_gated_client_that_skips_the_gate_fails_the_check(self) -> None:
        direct = canonical_origin(XWIKI) + UPSTREAM_BACKCHANNEL_ENDPOINTS[XWIKI][1]
        self.assertEqual(
            endpoint_findings(XWIKI, direct),
            [f"{direct} skips the logout gate {logout_gate_url(XWIKI)}"],
        )

    def test_a_gate_url_of_another_role_fails_the_check(self) -> None:
        foreign = logout_gate_url("web-app-matrix")
        self.assertEqual(len(endpoint_findings(XWIKI, foreign)), 2)

    def test_a_role_the_gate_does_not_serve_cannot_use_the_gate(self) -> None:
        self.assertFalse(gated(OPENCLOUD))
        self.assertIn(
            f"{logout_gate_url(OPENCLOUD)} reaches the logout gate, which serves no {OPENCLOUD}",
            endpoint_findings(OPENCLOUD, logout_gate_url(OPENCLOUD)),
        )

    def test_synapse_receives_logout_tokens_through_the_gate(self) -> None:
        (client,) = render_fragment(
            PROJECT_ROOT / "roles" / MATRIX / "templates/keycloak/clients.json.j2"
        )
        self.assertTrue(
            gated(MATRIX),
            "Synapse 1.165.0 answers a logout token whose kid is not in the JWKS "
            "with a 500: _verify_jwt lets authlib's ValueError past the JoseError "
            "handler of handle_backchannel_logout",
        )
        self.assertEqual(
            client["attributes"][BACKCHANNEL_LOGOUT_URL], logout_gate_url(MATRIX)
        )
        self.assertEqual(
            primary_domain_key(MATRIX),
            UPSTREAM_BACKCHANNEL_ENDPOINTS[MATRIX][0],
            "the gate forwards to lookup('tls', ..., 'url.origin'), the first "
            "canonical domain, which must stay the Synapse one",
        )

    def test_a_gated_client_with_the_origins_of_the_gate_fails_the_check(
        self,
    ) -> None:
        (client,) = render_fragment(
            PROJECT_ROOT / "roles" / XWIKI / "templates/keycloak/clients.json.j2"
        )
        gate_origins = onion_sibling(canonical_origin(LOGOUT_GATE))
        siblings = onion_sibling(canonical_origin(XWIKI))
        self.assertEqual(
            backchannel_findings({**client, "webOrigins": gate_origins}),
            [
                f"webOrigins {gate_origins} are not the canonical origin and its siblings {siblings}"
            ],
        )

    def test_the_opencloud_web_client_is_public(self) -> None:
        (client,) = render_fragment(
            PROJECT_ROOT / "roles" / OPENCLOUD / "templates/keycloak/clients.json.j2"
        )
        self.assertEqual(
            client["clientId"], role_config(OPENCLOUD, "services.sso.oidc.clients.web")
        )
        self.assertIs(
            client["publicClient"],
            True,
            "OpenCloud Web signs in from the browser and cannot keep a secret",
        )

    def test_the_openpost_client_logs_out_at_its_instance_provider_directly(
        self,
    ) -> None:
        (client,) = render_fragment(
            PROJECT_ROOT / "roles" / OPENPOST / "templates/keycloak/clients.json.j2"
        )
        self.assertFalse(
            gated(OPENPOST),
            "OpenPost v7.42.2 checks a logout token with go-oidc v3.21.0 VerifyLogout "
            "(signature, iss, aud, exp, jti, events, no nonce) and answers every "
            "failure with a 400, so its receiver needs no logout gate",
        )
        self.assertEqual(
            client["attributes"][BACKCHANNEL_LOGOUT_URL],
            canonical_origin(OPENPOST) + UPSTREAM_BACKCHANNEL_ENDPOINTS[OPENPOST][1],
        )
        self.assertIs(
            client["publicClient"],
            False,
            "OpenPost authenticates its code exchange with OPENPOST_OIDC_CLIENT_SECRET",
        )
        self.assertEqual(credential_findings(client), [])
        self.assertEqual(
            shared_client_id_reads(role_client_readers(OPENPOST)),
            [],
            "OpenPost must sign in through openpost-web, or no logout token names its sessions",
        )

    def test_every_backchannel_client_hands_its_app_the_claims_of_the_shared_client(
        self,
    ) -> None:
        shared = shared_client()
        for template, clients in self.clients.items():
            for client in clients:
                if BACKCHANNEL_LOGOUT_URL not in client["attributes"]:
                    continue
                with self.subTest(client=client["clientId"]):
                    self.assertEqual(
                        claim_findings(
                            client, shared, foreign_app_scopes(template.parts[-4])
                        ),
                        [],
                    )

    def test_a_client_without_the_group_claim_scope_fails_the_claims_check(
        self,
    ) -> None:
        group_scope = CONTEXT["KEYCLOAK_RBAC_GROUP_CLAIM"]
        client = {
            **self.backchannel[0],
            "defaultClientScopes": [
                scope
                for scope in self.backchannel[0]["defaultClientScopes"]
                if scope != group_scope
            ],
        }
        self.assertEqual(
            claim_findings(client, shared_client(), foreign_app_scopes("web-app-x")),
            [f"default scope {group_scope} of the shared client is no default scope"],
        )

    def test_a_client_without_its_app_scope_fails_the_claims_check(self) -> None:
        nextcloud = role_config(
            "web-app-keycloak", "services.keycloak.scopes.nextcloud"
        )
        self.assertEqual(
            claim_findings(
                self.backchannel[0],
                shared_client(),
                foreign_app_scopes("web-app-nextcloud"),
            ),
            [f"optional scope {nextcloud} of the shared client is missing"],
        )

    def test_a_client_without_a_mapper_of_the_shared_client_fails_the_claims_check(
        self,
    ) -> None:
        mapper = {
            "name": "username",
            "protocolMapper": "oidc-usermodel-property-mapper",
        }
        shared = {**shared_client(), "protocolMappers": [mapper]}
        self.assertEqual(
            claim_findings(
                self.backchannel[0], shared, foreign_app_scopes("web-app-x")
            ),
            [f"protocol mapper {mapper['name']} of the shared client is missing"],
        )

    def test_a_frontchannel_client_fails_the_backchannel_check(self) -> None:
        client = {
            **self.backchannel[0],
            "frontchannelLogout": True,
            "serviceAccountsEnabled": True,
        }
        self.assertEqual(len(backchannel_findings(client)), 2)

    def test_a_client_that_forgets_the_onion_sibling_fails_the_check(self) -> None:
        canonical = self.backchannel[0]["webOrigins"][0]
        client = {
            **self.backchannel[0],
            "webOrigins": [canonical],
            "attributes": {
                **self.backchannel[0]["attributes"],
                "post.logout.redirect.uris": canonical + "/*",
            },
        }
        siblings = onion_sibling(canonical)
        self.assertEqual(
            backchannel_findings(client),
            [
                f"webOrigins {[canonical]} are not the canonical origin and its siblings {siblings}",
                f"no post-logout redirect URI on the network sibling {siblings[1]}",
            ],
        )


class TestPerAppClientIdsFailLoudly(unittest.TestCase):
    def setUp(self) -> None:
        self.consumers = client_id_consumers()

    def test_no_per_app_client_id_falls_back_to_another_client(self) -> None:
        self.assertEqual(silent_client_fallbacks(self.consumers), [])

    def test_a_lookup_with_a_fallback_is_caught(self) -> None:
        sources = {
            "default-argument": "{{ lookup('config', application_id, 'services.sso.oidc.clients.synapse', OIDC.CLIENT.ID) }}",
            "default-filter": "{{ lookup('config', application_id, 'services.sso.oidc.clients.synapse') | default(OIDC.CLIENT.ID) }}",
            "strict": "{{ lookup('config', application_id, 'services.sso.oidc.clients.synapse') }}",
        }
        self.assertEqual(
            [finding.split(":")[0] for finding in silent_client_fallbacks(sources)],
            ["default-argument", "default-filter"],
        )

    def test_every_declared_client_is_read_outside_its_fragment(self) -> None:
        for template in CLIENT_TEMPLATES:
            role = template.parts[-4]
            with self.subTest(role=role):
                self.assertEqual(
                    unread_client_keys(role, role_client_readers(role)), []
                )


if __name__ == "__main__":
    unittest.main()
