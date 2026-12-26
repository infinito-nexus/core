# covers: roles/web-app-n8n/meta/networks.yml roles/web-app-n8n/templates/env.j2 roles/web-app-n8n/tests/unit/*/** utils/** templates/**
"""Who reaches n8n's own MCP server, and when it is on."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.networks.render import render_container_networks
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_NETWORKS

APP = "web-app-n8n"
ROLE = PROJECT_ROOT / "roles" / APP
BASE_URL = "http://n8n:5678"
ENV_VARIABLES = (
    "HOST_TIMEZONE",
    "N8N_ENCRYPTION_KEY",
    "N8N_HOSTNAME",
    "N8N_INTERNAL_PORT",
    "N8N_WEB_PROTOCOL",
)


def joins_n8n(services: dict) -> bool:
    """Whether a role with these service flags joins the network of n8n.

    Args:
        services: ``services`` section of the consuming role.
    """

    def lookup_config(_application_id, path, default):
        value = {"services": services}
        for part in path.split("."):
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value

    overlay = load_yaml(str(ROLE / ROLE_FILE_META_NETWORKS))["overlay"]
    rendered = render_container_networks(
        application_id="web-app-consumer",
        deployment_mode="compose",
        registry={"n8n": {"role": APP, "entity_name": "n8n", "overlay": overlay}},
        entity_name=entity_name,
        lookup_config=lookup_config,
        lookup_database=lambda _application_id, _key: "",
    )
    return "n8n:" in rendered


def mcp_environment(enabled: bool) -> dict[str, str]:
    """The MCP lines of n8n's environment file.

    Args:
        enabled: whether the role offers the instance-level MCP server.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        loader=DictLoader({"roles/sys-svc-container/templates/env.j2": ""}),
    )
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = str
    env.globals["lookup"] = lambda name, *_terms: (
        SimpleNamespace(enabled=False) if name == "email" else "stub"
    )
    text = env.from_string(read_text(str(ROLE / "templates/env.j2"))).render(
        **dict.fromkeys(ENV_VARIABLES, "stub"),
        application_id=APP,
        N8N_HOOK_FILES=[],
        N8N_INSTANCE_MCP_BASE_URL=BASE_URL,
        N8N_INSTANCE_MCP_ENABLED=enabled,
        N8N_LITELLM_ENABLED=False,
        N8N_SSO_ENABLED=False,
    )
    lines = (line.partition("=") for line in text.splitlines())
    return {key: value for key, _, value in lines if key.startswith("N8N_MCP_")}


class TestInstanceMcp(unittest.TestCase):
    def test_a_role_that_uses_the_instance_mcp_reaches_n8n(self) -> None:
        flags = {"enabled": True, "shared": True, "instance_mcp": True}
        self.assertTrue(joins_n8n({"n8n": flags}))

    def test_naming_n8n_alone_opens_nothing(self) -> None:
        for flags in (
            {"enabled": True, "shared": True},
            {"enabled": False, "shared": False, "instance_mcp": True},
        ):
            with self.subTest(flags=flags):
                self.assertFalse(joins_n8n({"n8n": flags}))

    def test_the_server_is_on_only_for_a_role_that_uses_it(self) -> None:
        self.assertEqual(
            mcp_environment(enabled=True),
            {
                "N8N_MCP_MANAGED_BY_ENV": "true",
                "N8N_MCP_ACCESS_ENABLED": "true",
                "N8N_MCP_BASE_URL": BASE_URL,
            },
        )
        self.assertEqual(mcp_environment(enabled=False), {})


if __name__ == "__main__":
    unittest.main()
