from __future__ import annotations

import importlib
import importlib.util
import json
import unittest

from jinja2 import ChainableUndefined, DictLoader, Environment, select_autoescape

from plugins.filter.network_of import network_suffix
from tests.lint.ansible.services.test_mcp_adapter_env_rendered import (
    OIDC,
    PROJECT_ROOT,
    TOR_ORIGIN,
    oidc_client,
)
from utils.cache.files import read_text

ENV = PROJECT_ROOT / "roles" / "svc-ai-agent-broker" / "templates" / "env.j2"
INCLUDE = "roles/sys-svc-container/templates/env.j2"
DOTENV = importlib.import_module("plugins.filter.dotenv")

_spec = importlib.util.spec_from_file_location("broker_env_oidc", OIDC)
oidc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oidc)


def rendered(origin: str) -> dict[str, str]:
    """
    Args:
        origin: the Keycloak origin ``OIDC.CLIENT`` is derived from.

    Returns:
        The broker's env file as a mapping, values unquoted.
    """
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=DictLoader({INCLUDE: ""}),
        undefined=ChainableUndefined,
    )
    environment.filters["dotenv_quote"] = DOTENV.dotenv_quote
    environment.filters["to_json"] = lambda value: json.dumps(value, default=str)
    environment.filters["bool"] = bool
    environment.filters["network_suffix"] = network_suffix
    text = environment.from_string(read_text(str(ENV))).render(
        OIDC={"CLIENT": oidc_client(origin)},
        AGENT_BROKER_AUDIENCE="agent-broker",
        AGENT_BROKER_CALLER_CLIENTS=["openwebui"],
    )
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key: DOTENV.dotenv_unquote(value) for key, value in pairs}


class TestBrokerEnvTemplate(unittest.TestCase):
    def test_a_tor_keycloak_origin_renders_a_key_set_the_verifier_fetches(
        self,
    ) -> None:
        env = rendered(TOR_ORIGIN)
        checker = oidc.from_environment(env, "BROKER_OIDC")
        self.assertTrue(
            oidc.transport_secured(checker.jwks_url, env["BROKER_OIDC_ONION_SUFFIX"])
        )

    def test_negative_control_a_plain_http_clearnet_origin_is_not_fetched(
        self,
    ) -> None:
        env = rendered("http://auth.example")
        checker = oidc.from_environment(env, "BROKER_OIDC")
        self.assertFalse(
            oidc.transport_secured(checker.jwks_url, env["BROKER_OIDC_ONION_SUFFIX"])
        )


if __name__ == "__main__":
    unittest.main()
