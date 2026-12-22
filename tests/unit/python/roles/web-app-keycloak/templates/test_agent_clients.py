from __future__ import annotations

import copy
import importlib
import json
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .test_realm_import_json import (
    CONTEXT,
    PROJECT_ROOT,
    fake_lookup,
    render,
)

CLIENT_APPS = importlib.import_module(
    "tests.lint.roles.web-app-keycloak.templates.test_realm_import_json"
).CLIENT_APPS

BROKER = "agent-broker"
ADAPTER = "mcp-adapter"
ADAPTERS = CONTEXT["MCP_ADAPTER_AUDIENCES"]
IDENTITY = "agent-identity"
OPENWEBUI = "openwebui-web"
AGENT_TEMPLATE = "roles/web-app-keycloak/templates/import/clients/agent.json.j2"
EXCHANGE = "standard.token.exchange.enabled"
JWK = {"kty": "EC", "crv": "P-256", "x": "eA", "y": "eQ", "kid": "k1"}
ANSWERS = {
    ("svc-ai-agent-broker", "services.sso.oidc.clients.broker"): BROKER,
    ("web-app-keycloak", "services.keycloak.audiences.mcp_adapter"): ADAPTER,
    ("web-app-keycloak", "services.keycloak.scopes.agent_identity"): IDENTITY,
    ("web-app-openwebui", "services.sso.oidc.clients.web"): OPENWEBUI,
}
FLOWS = (
    "standardFlowEnabled",
    "implicitFlowEnabled",
    "directAccessGrantsEnabled",
    "serviceAccountsEnabled",
    "publicClient",
)


def answer(name, *args, **kwargs):
    if name == "config" and (args[0], str(args[-1])) in ANSWERS:
        return ANSWERS[(args[0], str(args[-1]))]
    if name == "config" and str(args[-1]).startswith("services.sso.oidc.clients."):
        return f"{args[0]}-{str(args[-1]).rsplit('.', 1)[-1]}"
    return fake_lookup(name, *args, **kwargs)


def agent_client(source: str | None = None, reach: list[str] | None = None) -> dict:
    """
    Args:
        source: replaces the text of the agent client template.
        reach: the adapter audiences the agent may reach, the first one by default.

    Returns:
        The client the ``agent_client`` macro renders for ``asst0biber``.
    """
    environment = Environment(  # noqa: S701 - renders realm JSON, not markup
        loader=FileSystemLoader(str(PROJECT_ROOT)), undefined=StrictUndefined
    )
    environment.filters["to_json"] = json.dumps
    template = (
        environment.from_string(source)
        if source is not None
        else environment.get_template(AGENT_TEMPLATE)
    )
    rendered = template.module.agent_client(
        "asst0biber",
        JWK,
        [IDENTITY, "groups"],
        ADAPTERS[:1] if reach is None else reach,
    )
    return json.loads(str(rendered))


def client(realm: dict, client_id: str) -> dict:
    matches = [c for c in realm["clients"] if c["clientId"] == client_id]
    if len(matches) != 1:
        raise AssertionError(f"{len(matches)} clients {client_id}")
    return matches[0]


def exchangers(realm: dict) -> list[str]:
    """
    Returns:
        Every client of ``realm`` with standard token exchange on.
    """
    return sorted(
        c["clientId"]
        for c in realm["clients"]
        if (c.get("attributes") or {}).get(EXCHANGE) == "true"
    )


def password_findings(clients: list[dict]) -> list[str]:
    """
    Returns:
        Every way one of ``clients`` could issue a token for a password or a
        secret instead of a signed client assertion.
    """
    findings = []
    for entry in clients:
        name = entry["clientId"]
        if entry.get("directAccessGrantsEnabled") is not False:
            findings.append(f"{name}: direct access grant")
        if entry.get("publicClient") is not False:
            findings.append(f"{name}: public")
        if entry.get("clientAuthenticatorType") != "client-jwt":
            findings.append(
                f"{name}: authenticates with {entry.get('clientAuthenticatorType')}"
            )
        if entry.get("secret"):
            findings.append(f"{name}: carries a secret")
    return findings


def gated_pieces(realm: dict) -> list[str]:
    """
    Returns:
        The adapter audience clients and the ``agent-identity`` scope, as far
        as ``realm`` holds them.
    """
    return [
        c["clientId"] for c in realm["clients"] if c["clientId"].startswith(ADAPTER)
    ] + [s["name"] for s in realm["clientScopes"] if s["name"] == IDENTITY]


def keycloak_var(name: str) -> str:
    """
    Args:
        name: a variable of roles/web-app-keycloak/vars/main.yml.

    Returns:
        Its raw, unrendered value.
    """
    return load_yaml_any(
        str(PROJECT_ROOT / "roles" / "web-app-keycloak" / ROLE_FILE_VARS_MAIN)
    )[name]


def on_keycloak_host(expression: str, groups: dict) -> str:
    """
    Args:
        expression: a Jinja expression of the Keycloak role's vars.
        groups: the inventory's ``groups``; the Keycloak host is in none of them.

    Returns:
        The expression rendered on the Keycloak host.
    """
    return (
        Environment(autoescape=True)
        .from_string(expression)
        .render(groups=groups, group_names=["web-app-keycloak"])
    )


def audiences(mappers: list[dict]) -> set[str]:
    return {
        m["config"]["included.custom.audience"]
        for m in mappers
        if m["protocolMapper"] == "oidc-audience-mapper"
        and m["config"].get("access.token.claim") == "true"
        and m["config"].get("id.token.claim") != "true"
    }


def adapters_reached(entry: dict) -> list[str]:
    """
    Returns:
        Every adapter whose own audience a token of the client ``entry`` names.
    """
    named = audiences(entry.get("protocolMappers", []))
    return [adapter for adapter in ADAPTERS if adapter in named]


class TestAgentClients(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.realm = json.loads(render([], client_apps=CLIENT_APPS, answer=answer))

    def test_only_the_agent_broker_exchanges_tokens(self) -> None:
        self.assertEqual([BROKER], exchangers(self.realm))
        self.assertEqual("false", agent_client()["attributes"][EXCHANGE])

    def test_the_exchange_check_catches_exchange_on_the_default_client(self) -> None:
        planted = copy.deepcopy(self.realm)
        client(planted, "example.com")["attributes"][EXCHANGE] = "true"
        self.assertNotEqual([BROKER], exchangers(planted))

    def test_no_agent_client_uses_a_password(self) -> None:
        clients = [
            client(self.realm, BROKER),
            *(client(self.realm, adapter) for adapter in ADAPTERS),
            agent_client(),
        ]
        self.assertEqual([], password_findings(clients))

    def test_the_password_check_catches_a_direct_grant_in_the_agent_template(
        self,
    ) -> None:
        source = read_text(str(PROJECT_ROOT / AGENT_TEMPLATE)).replace(
            '"directAccessGrantsEnabled": false', '"directAccessGrantsEnabled": true'
        )
        self.assertEqual(
            ["agent-asst0biber: direct access grant"],
            password_findings([agent_client(source)]),
        )

    def test_the_mcp_adapter_clients_have_no_flow(self) -> None:
        for name in ADAPTERS:
            with self.subTest(adapter=name):
                adapter = client(self.realm, name)
                self.assertEqual(
                    dict.fromkeys(FLOWS, False), {f: adapter[f] for f in FLOWS}
                )
                self.assertFalse(
                    [
                        u
                        for u in self.realm["users"]
                        if u.get("serviceAccountClientId") == name
                    ]
                )

    def test_every_adapter_has_its_own_audience_and_none_is_shared(self) -> None:
        self.assertEqual(ADAPTERS, gated_pieces(self.realm)[:-1])
        self.assertNotIn(ADAPTER, [c["clientId"] for c in self.realm["clients"]])

    def test_an_agent_token_names_exactly_the_adapters_it_may_reach(self) -> None:
        for reach in ([], ADAPTERS[:1], ADAPTERS):
            with self.subTest(reach=reach):
                mappers = agent_client(reach=reach)["protocolMappers"]
                self.assertEqual(set(reach), audiences(mappers))

    def test_negative_control_a_template_granting_every_adapter_is_caught(
        self,
    ) -> None:
        source = read_text(str(PROJECT_ROOT / AGENT_TEMPLATE)).replace(
            "for agent_audience in adapter_audiences",
            f"for agent_audience in {ADAPTERS!r}",
        )
        mappers = agent_client(source, reach=ADAPTERS[:1])["protocolMappers"]
        self.assertNotEqual(set(ADAPTERS[:1]), audiences(mappers))

    def test_the_agent_broker_has_no_browser_or_password_flow(self) -> None:
        broker = client(self.realm, BROKER)
        self.assertEqual(
            [False, False, False],
            [
                broker[f]
                for f in (
                    "standardFlowEnabled",
                    "implicitFlowEnabled",
                    "directAccessGrantsEnabled",
                )
            ],
        )

    def test_no_broker_token_names_any_adapter(self) -> None:
        broker = client(self.realm, BROKER)
        self.assertEqual([], adapters_reached(broker))

    def test_negative_control_a_broker_mapping_an_adapter_is_caught(self) -> None:
        planted = copy.deepcopy(client(self.realm, BROKER))
        widened = copy.deepcopy(client(self.realm, OPENWEBUI)["protocolMappers"][0])
        widened["config"]["included.custom.audience"] = ADAPTERS[0]
        planted["protocolMappers"].append(widened)
        self.assertEqual(ADAPTERS[:1], adapters_reached(planted))

    def test_agent_identity_carries_owner_and_the_broker_audience_only(self) -> None:
        scope = next(s for s in self.realm["clientScopes"] if s["name"] == IDENTITY)
        owner = [
            m["config"]
            for m in scope["protocolMappers"]
            if m["config"].get("claim.name") == "owner"
        ]
        self.assertEqual(["agent_owner"], [c["user.attribute"] for c in owner])
        self.assertEqual(["true"], [c["access.token.claim"] for c in owner])
        self.assertEqual({BROKER}, audiences(scope["protocolMappers"]))

    def test_agent_identity_is_a_default_scope_of_agent_clients_only(self) -> None:
        holders = [
            c["clientId"]
            for c in self.realm["clients"]
            if IDENTITY
            in c.get("defaultClientScopes", []) + c.get("optionalClientScopes", [])
        ]
        self.assertEqual([], holders)
        self.assertNotIn(IDENTITY, self.realm["defaultDefaultClientScopes"])
        self.assertNotIn(IDENTITY, self.realm["defaultOptionalClientScopes"])
        self.assertIn(IDENTITY, agent_client()["defaultClientScopes"])

    def test_a_realm_without_adapters_or_broker_holds_neither_piece(self) -> None:
        realm = json.loads(
            render(
                [],
                client_apps=CLIENT_APPS,
                answer=answer,
                overrides={
                    "MCP_ADAPTER_AUDIENCES": [],
                    "KEYCLOAK_AGENT_IDENTITY_ENABLED": False,
                },
            )
        )
        self.assertEqual([], gated_pieces(realm))

    def test_negative_control_the_enabled_realm_holds_both_pieces(self) -> None:
        self.assertEqual([*ADAPTERS, IDENTITY], gated_pieces(self.realm))

    def test_the_identity_scope_follows_a_broker_on_any_host(self) -> None:
        gate = keycloak_var("KEYCLOAK_AGENT_IDENTITY_ENABLED")
        for groups, expected in (
            ({"svc-ai-agent-broker": ["agents-host"]}, "True"),
            ({"svc-ai-agent-broker": []}, "False"),
            ({}, "False"),
        ):
            with self.subTest(groups=groups):
                self.assertEqual(expected, on_keycloak_host(gate, groups))

    def test_negative_control_a_per_host_gate_misses_a_remote_broker(self) -> None:
        per_host = "{{ 'svc-ai-agent-broker' in group_names }}"
        self.assertEqual(
            "False",
            on_keycloak_host(per_host, {"svc-ai-agent-broker": ["agents-host"]}),
        )

    def test_openwebui_tokens_name_the_broker_alone(self) -> None:
        mappers = client(self.realm, OPENWEBUI).get("protocolMappers", [])
        self.assertEqual({BROKER}, audiences(mappers))

    def test_the_audience_check_catches_an_openwebui_token_for_the_adapter(
        self,
    ) -> None:
        planted = copy.deepcopy(self.realm)
        openwebui = client(planted, OPENWEBUI)
        widened = copy.deepcopy(openwebui["protocolMappers"][0])
        widened["config"]["included.custom.audience"] = ADAPTERS[0]
        openwebui["protocolMappers"].append(widened)
        self.assertNotEqual({BROKER}, audiences(openwebui["protocolMappers"]))


if __name__ == "__main__":
    unittest.main()
