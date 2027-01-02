from __future__ import annotations

import json
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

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
    )
    return load_yaml_str(text)


class TestBotDesktopLocation(unittest.TestCase):
    def test_the_declared_location_reaches_the_agent_config(self) -> None:
        for location in ("auto", "terminal", "gateway"):
            with self.subTest(location=location):
                self.assertEqual(
                    {"placement": location}, render(location)["bot_desktop"]
                )


class TestAccessLogPlugin(unittest.TestCase):
    def test_both_files_of_the_enabled_plugin_are_mounted_where_hermes_looks(
        self,
    ) -> None:
        volumes = load_yaml(TEMPLATES.parent / ROLE_FILE_META_VOLUMES)
        mounted = {
            mount["target"]
            for volume in volumes.values()
            for mount in volume["mounts"]
            if Path(mount["target"]).is_relative_to("/opt/hermes/plugins")
        }
        self.assertEqual(
            mounted,
            {
                f"/opt/hermes/plugins/{name}/{file}"
                for name in render("auto")["plugins"]["enabled"]
                for file in ("plugin.yaml", "__init__.py")
            },
        )


if __name__ == "__main__":
    unittest.main()
