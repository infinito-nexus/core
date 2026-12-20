from __future__ import annotations

import json
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

TEMPLATES = PROJECT_ROOT / "roles/web-app-hermes/templates"


def render(location: str) -> dict:
    """Args:
        location: value of HERMES_BOT_DESKTOP_LOCATION.

    Returns:
        The rendered config.yaml, parsed.
    """
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["to_json"] = json.dumps
    env.filters["bool"] = bool
    env.filters["mcp_renderable_servers"] = list
    env.filters["mcp_authorization"] = str
    text = env.get_template("config.yaml.j2").render(
        HERMES_MCP_SERVERS=[],
        HERMES_WEBUI_ENABLED=False,
        HERMES_LITELLM_ENABLED=False,
        HERMES_MODEL="",
        HERMES_BOT_DESKTOP_LOCATION=location,
        HERMES_TERMINAL_CONFIG={},
        HERMES_VAULT_ENABLED=False,
    )
    return load_yaml_str(text)


class TestBotDesktopLocation(unittest.TestCase):
    def test_the_declared_location_reaches_the_agent_config(self) -> None:
        for location in ("auto", "terminal", "gateway"):
            with self.subTest(location=location):
                self.assertEqual(
                    {"placement": location}, render(location)["bot_desktop"]
                )


if __name__ == "__main__":
    unittest.main()
