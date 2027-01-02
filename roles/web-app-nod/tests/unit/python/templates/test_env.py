# covers: roles/web-app-nod/** roles/web-app-nod/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/**
"""Which model and which key the Nod server gets."""

from __future__ import annotations

import base64
import unittest
from types import SimpleNamespace

from ansible.plugins.filter.core import regex_replace, to_bool
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.manager.value_generator import ValueGenerator
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-nod"
VARS = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
SECRETS = load_yaml(str(ROLE / ROLE_FILE_META_SECRETS))["credentials"]
MODEL_KEYS = (
    "LLM_PROVIDER",
    "LLM_MODEL",
    "OPENAI_COMPATIBLE_BASE_URL",
    "OPENAI_COMPATIBLE_API_KEY",
)
VAULT_KEY_BYTES = 32


def environment() -> Environment:
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader({"roles/sys-svc-container/templates/env.j2": ""}),
    )
    env.filters["bool"] = to_bool
    env.filters["dotenv_quote"] = str
    env.filters["regex_replace"] = regex_replace
    return env


def render(litellm: bool) -> dict[str, str]:
    """Render the environment file of the server.

    Args:
        litellm: whether the model gateway is usable.

    Returns:
        The rendered variables.
    """
    env = environment()
    env.globals["lookup"] = lambda name, *_terms: f"value-of-{name}"
    text = env.from_string(read_text(str(ROLE / "templates/env/nod.j2"))).render(
        application_id="web-app-nod",
        AI_AGENT_MODEL="chat",
        LITELLM_OPENAI_BASE_LOCAL_URL="http://litellm:4000/v1",
        NOD_ACCESS_TOKEN="token",
        NOD_BROWSER_CONTAINER="nod-browser-main",
        NOD_DATA_ROOT="/var/lib/nod",
        NOD_GATEWAY_WAIT_SECONDS=300,
        NOD_LITELLM_ENABLED=litellm,
        NOD_PORT_INTERNAL=4310,
        NOD_PUBLIC_URL="https://nod.example.test",
        NOD_RUNTIME_URL="tcp://runtime:2375",
        NOD_VAULT_KEY="key",
        NOD_WORKSPACE_CONTAINER="nod-workspace-main",
    )
    return dict(line.split("=", 1) for line in text.splitlines() if line)


class TestModel(unittest.TestCase):
    def test_the_gateway_model_is_the_selected_one(self) -> None:
        rendered = render(litellm=True)
        self.assertEqual(
            {key: rendered[key] for key in MODEL_KEYS},
            {
                "LLM_PROVIDER": "compatible",
                "LLM_MODEL": "chat",
                "OPENAI_COMPATIBLE_BASE_URL": "http://litellm:4000/v1",
                "OPENAI_COMPATIBLE_API_KEY": "value-of-litellm_api_key",
            },
        )

    def test_without_the_gateway_the_owner_picks_a_model(self) -> None:
        self.assertEqual(set(MODEL_KEYS) & set(render(litellm=False)), set())


class TestN8nConnection(unittest.TestCase):
    def handed_over(self, *, n8n: bool, owner: str) -> str:
        """Render the environment file of the browser tests.

        Args:
            n8n: whether the n8n of this host is enabled for Nod.
            owner: the account Nod belongs to.

        Returns:
            What the browser tests are told about the n8n connection.
        """
        env = environment()
        account = SimpleNamespace(email="a@b.test", password="p", username=owner)
        env.globals["lookup"] = lambda *_terms: account
        connected = env.from_string(VARS["NOD_N8N_CONNECTED_BY_DEPLOY"]).render(
            NOD_N8N_ENABLED=n8n, NOD_OWNER=owner
        )
        text = env.from_string(
            read_text(str(ROLE / "templates/playwright.env.j2"))
        ).render(
            application_id="web-app-nod",
            DOMAIN_PRIMARY="example.test",
            NOD_ACCESS_TOKEN="token",
            NOD_N8N_CONNECTED_BY_DEPLOY=connected,
            NOD_OWNER_USERNAME=owner,
            NOD_PORT_INTERNAL=4310,
            OIDC=SimpleNamespace(CLIENT=SimpleNamespace(ISSUER_URL="https://sso")),
        )
        return dict(
            line.split("=", 1)
            for line in text.splitlines()
            if line and not line.startswith("#")
        )["NOD_N8N_CONNECTED"]

    def test_the_browser_tests_expect_what_the_deploy_does(self) -> None:
        for n8n, owner, expected in (
            (True, "platform_administrator", "true"),
            (True, "biber", "false"),
            (False, "platform_administrator", "false"),
        ):
            with self.subTest(n8n=n8n, owner=owner):
                self.assertEqual(self.handed_over(n8n=n8n, owner=owner), expected)


class TestVaultKey(unittest.TestCase):
    def test_nod_gets_the_bare_base64_text_of_32_bytes(self) -> None:
        spec = SECRETS["vault_key"]
        generated = ValueGenerator().generate_value(spec["algorithm"])
        env = environment()
        env.globals["lookup"] = lambda *_terms: generated
        rendered = env.from_string(VARS["NOD_VAULT_KEY"]).render(application_id="nod")
        self.assertEqual(
            len(base64.b64decode(rendered, validate=True)), VAULT_KEY_BYTES
        )


if __name__ == "__main__":
    unittest.main()
