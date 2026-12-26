# covers: roles/web-app-nod/** roles/web-app-nod/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/**
"""Which model and which key the Nod server gets."""

from __future__ import annotations

import base64
import unittest

from ansible.plugins.filter.core import regex_replace, to_bool
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.bind_any import BIND_ANY_IPV4
from tests.utils.templating import as_lookup, bind_any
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


def render(litellm: bool, dual: bool = False) -> dict[str, str]:
    """Render the environment file of the server.

    Args:
        litellm: whether the model gateway is usable.
        dual: whether the role network is dual-stack.

    Returns:
        The rendered variables.
    """
    env = environment()
    env.globals["lookup"] = lambda name, *terms: (
        as_lookup(bind_any(dual)(*terms)) if name == "bind_any" else f"value-of-{name}"
    )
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


class TestHost(unittest.TestCase):
    def test_the_server_listens_on_every_family_of_its_network(self) -> None:
        self.assertEqual(
            [BIND_ANY_IPV4, "::"],
            [render(litellm=False, dual=dual)["NOD_HOST"] for dual in (False, True)],
        )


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
