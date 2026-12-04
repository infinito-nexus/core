from __future__ import annotations

import importlib.util
import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar
from jinja2 import Environment

from tests.lint.ansible.services.test_mcp_adapter_env_rendered import (
    AI_VARS,
    AUDIENCE_PREFIX,
    BROKER_CLIENT,
    OIDC,
    PROVIDER_VALUES,
    STATIC_CLIENTS,
    TEMPLATE,
    TOR_ORIGIN,
    ai_var,
    rbac_group_path,
    render,
)
from utils.cache.files import read_text
from utils.roles.rbac.scoped import MCP_LEGACY_ROLE

PROVIDER = PROVIDER_VALUES["ADAPTER_CONTRACT"]["provider"]


def own_audience(provider: str) -> str:
    """
    Args:
        provider: an adapter provider's application id.

    Returns:
        The audience ``MCP_ADAPTER_AUDIENCES`` of group_vars/all/16_ai.yml
        gives that provider's adapter.
    """
    loader = DataLoader()
    declared = loader.load_from_file(str(AI_VARS), trusted_as_template=True)
    variables = {
        "MCP_ADAPTER_AUDIENCES": declared["MCP_ADAPTER_AUDIENCES"],
        "MCP_ADAPTER_OIDC_PROVIDERS": [provider],
        "MCP_ADAPTER_AUDIENCE_PREFIX": AUDIENCE_PREFIX,
    }
    (audience,) = Templar(loader=loader, variables=variables).template(
        variables["MCP_ADAPTER_AUDIENCES"]
    )
    return audience


_spec = importlib.util.spec_from_file_location("adapter_oidc_template", OIDC)
oidc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oidc)


def mode_of(expression: str, opted_in: list[str]) -> str:
    """
    Args:
        expression: the ``MCP_ADAPTER_AUTH_MODE`` expression.
        opted_in: the value of ``MCP_ADAPTER_OIDC_PROVIDERS``.

    Returns:
        The mode the expression gives the provider.
    """
    return (
        Environment(autoescape=True)
        .from_string(expression)
        .render(application_id=PROVIDER, MCP_ADAPTER_OIDC_PROVIDERS=opted_in)
    )


def mode_mismatches(expression: str) -> list[str]:
    """
    Args:
        expression: the ``MCP_ADAPTER_AUTH_MODE`` expression.

    Returns:
        Every case whose mode is not ``oidc`` exactly when the provider opted in.
    """
    cases = {
        "opted in": ([PROVIDER], "oidc"),
        "another provider opted in": (["web-app-other"], "bearer"),
        "nobody opted in": ([], "bearer"),
    }
    return [
        name
        for name, (opted_in, mode) in cases.items()
        if mode_of(expression, opted_in) != mode
    ]


class TestEnvironmentTemplate(unittest.TestCase):
    def test_auth_mode_is_bearer_unless_the_provider_opted_in(self) -> None:
        self.assertEqual([], mode_mismatches(ai_var("MCP_ADAPTER_AUTH_MODE")))

    def test_negative_control_a_mode_ignoring_the_opt_in_is_caught(self) -> None:
        blind = ai_var("MCP_ADAPTER_AUTH_MODE").replace(
            "MCP_ADAPTER_OIDC_PROVIDERS", "[application_id]"
        )
        self.assertTrue(mode_mismatches(blind))

    def test_the_adapter_renders_the_mode_it_is_given(self) -> None:
        source = read_text(str(TEMPLATE))
        for mode in ("oidc", "bearer"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    mode, render(source, mode, PROVIDER_VALUES)["ADAPTER_AUTH_MODE"]
                )

    def test_oidc_mode_checks_the_adapters_own_audience(self) -> None:
        checker = oidc.from_environment(
            render(read_text(str(TEMPLATE)), "oidc", PROVIDER_VALUES), "ADAPTER_OIDC"
        )
        self.assertEqual(own_audience(PROVIDER), checker.audience)

    def test_negative_control_a_shared_audience_is_caught(self) -> None:
        shared = read_text(str(TEMPLATE)).replace(
            "MCP_ADAPTER_AUDIENCE_PREFIX ~ '-' ~ application_id",
            "MCP_ADAPTER_AUDIENCE_PREFIX",
        )
        rendered = render(shared, "oidc", PROVIDER_VALUES)
        self.assertNotEqual(own_audience(PROVIDER), rendered["ADAPTER_OIDC_AUDIENCE"])

    def test_every_mode_admits_the_static_consumers_by_their_own_bearer(
        self,
    ) -> None:
        source = read_text(str(TEMPLATE))
        for mode in ("oidc", "bearer"):
            with self.subTest(mode=mode):
                asked: list[tuple[str, bool]] = []
                rendered = render(source, mode, PROVIDER_VALUES, clients_asked=asked)
                self.assertEqual([(PROVIDER, mode == "oidc")], asked)
                self.assertEqual(
                    STATIC_CLIENTS, json.loads(rendered["ADAPTER_CLIENTS"])
                )
                self.assertEqual(
                    PROVIDER_VALUES["ADAPTER_BEARER"], rendered["ADAPTER_BEARER"]
                )

    def test_the_cli_test_client_joins_only_a_test_runtimes_bearer_mode(
        self,
    ) -> None:
        source = read_text(str(TEMPLATE))
        tester = ai_var("MCP_TEST_CONSUMER")
        for mode, test_runtime, admitted in (
            ("bearer", True, True),
            ("bearer", False, False),
            ("oidc", True, False),
        ):
            with self.subTest(mode=mode, test_runtime=test_runtime):
                clients = json.loads(
                    render(source, mode, PROVIDER_VALUES, test_runtime=test_runtime)[
                        "ADAPTER_CLIENTS"
                    ]
                )
                self.assertEqual(admitted, tester in clients)

    def test_bearer_mode_carries_the_provider_bearer_and_no_issuer(self) -> None:
        rendered = render(read_text(str(TEMPLATE)), "bearer", PROVIDER_VALUES)
        self.assertEqual(PROVIDER_VALUES["ADAPTER_BEARER"], rendered["ADAPTER_BEARER"])
        self.assertNotIn("ADAPTER_OIDC_ISSUER", rendered)

    def test_oidc_mode_admits_the_broker_and_the_contract_client_only_when_enabled(
        self,
    ) -> None:
        source = read_text(str(TEMPLATE))
        contract = ai_var("MCP_CONTRACT_CLIENT_ID")
        for enabled, expected in (
            (False, {BROKER_CLIENT}),
            (True, {BROKER_CLIENT, contract}),
        ):
            with self.subTest(contract_client=enabled):
                checker = oidc.from_environment(
                    render(source, "oidc", PROVIDER_VALUES, enabled), "ADAPTER_OIDC"
                )
                self.assertEqual(expected, set(checker.azp))
                self.assertEqual({}, checker.agents)

    def test_oidc_mode_requires_the_providers_own_mcp_group(self) -> None:
        asked: list[tuple[str, str]] = []
        rendered = render(
            read_text(str(TEMPLATE)), "oidc", PROVIDER_VALUES, group_paths=asked
        )
        self.assertEqual([(PROVIDER, MCP_LEGACY_ROLE)], asked)
        self.assertEqual(
            "/" + rbac_group_path(PROVIDER, MCP_LEGACY_ROLE),
            rendered["ADAPTER_OIDC_GROUP"],
        )

    def test_a_tor_keycloak_origin_renders_a_key_set_the_verifier_fetches(
        self,
    ) -> None:
        env = render(
            read_text(str(TEMPLATE)), "oidc", PROVIDER_VALUES, origin=TOR_ORIGIN
        )
        checker = oidc.from_environment(env, "ADAPTER_OIDC")
        self.assertTrue(
            oidc.transport_secured(checker.jwks_url, env["ADAPTER_OIDC_ONION_SUFFIX"])
        )

    def test_negative_control_a_plain_http_clearnet_origin_is_not_fetched(
        self,
    ) -> None:
        env = render(
            read_text(str(TEMPLATE)),
            "oidc",
            PROVIDER_VALUES,
            origin="http://auth.example",
        )
        checker = oidc.from_environment(env, "ADAPTER_OIDC")
        self.assertFalse(
            oidc.transport_secured(checker.jwks_url, env["ADAPTER_OIDC_ONION_SUFFIX"])
        )

    def test_agent_tokens_render_only_in_bearer_mode(self) -> None:
        source = read_text(str(TEMPLATE))
        self.assertNotIn(
            "ADAPTER_AGENT_TOKENS", render(source, "oidc", PROVIDER_VALUES)
        )
        self.assertIn("ADAPTER_AGENT_TOKENS", render(source, "bearer", PROVIDER_VALUES))

    def test_the_contract_survives_compose_interpolation(self) -> None:
        values = {**PROVIDER_VALUES, "ADAPTER_CONTRACT": {"path": "/a/$id"}}
        rendered = render(read_text(str(TEMPLATE)), "bearer", values)
        self.assertEqual(
            {"path": "/a/$id"},
            json.loads(rendered["ADAPTER_CONTRACT"].replace("$$", "$")),
        )


if __name__ == "__main__":
    unittest.main()
