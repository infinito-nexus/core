from __future__ import annotations

import ipaddress
import json
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

TEMPLATES = PROJECT_ROOT / "roles/web-app-hermes/templates"
PORT = 4711


def render(
    location: str = "auto",
    language: str = "",
    webui: bool = False,
    threshold_tokens: int | str = 0,
) -> dict:
    """Args:
        location: value of HERMES_BOT_DESKTOP_LOCATION.
        language: value of HERMES_SPEECH_LANGUAGE.
        webui: value of HERMES_WEBUI_ENABLED.
        threshold_tokens: value of HERMES_COMPRESSION_THRESHOLD_TOKENS.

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
        HERMES_WEBUI_ENABLED=webui,
        HERMES_WEBUI_PORT_INTERNAL=PORT,
        HERMES_DASHBOARD_CONFIG={"trusted_proxies": ["198.51.100.0/24"]},
        HERMES_LITELLM_ENABLED=False,
        HERMES_MODEL="",
        HERMES_BOT_DESKTOP_LOCATION=location,
        HERMES_SPEECH_LANGUAGE=language,
        HERMES_SPEECH_MODEL="small",
        HERMES_COMPRESSION_THRESHOLD_TOKENS=threshold_tokens,
    )
    return load_yaml_str(text)


class TestBotDesktopLocation(unittest.TestCase):
    def test_the_declared_location_reaches_the_agent_config(self) -> None:
        for location in ("auto", "terminal", "gateway"):
            with self.subTest(location=location):
                self.assertEqual(
                    {"placement": location}, render(location)["bot_desktop"]
                )


class TestCompressionCap(unittest.TestCase):
    def test_the_cap_reaches_the_agent_config_as_a_number(self) -> None:
        for value, expected in (("120000", 120000), (0, 0)):
            with self.subTest(value=value):
                self.assertEqual(
                    {"threshold_tokens": expected},
                    render(threshold_tokens=value)["compression"],
                )


class TestSpeech(unittest.TestCase):
    def test_an_empty_language_is_written_so_that_hermes_detects_it(self) -> None:
        for language in ("", "de"):
            with self.subTest(language=language):
                self.assertEqual(
                    {"language": language, "local": {"model": "small"}},
                    render("auto", language)["stt"],
                )


class TestWebapp(unittest.TestCase):
    def test_the_gateway_serves_the_page_on_every_interface_and_every_address(
        self,
    ) -> None:
        webapp = render(webui=True)["webapp"]
        self.assertTrue(webapp["enabled"])
        self.assertTrue(ipaddress.ip_address(webapp["host"]).is_unspecified)
        self.assertEqual(PORT, webapp["port"])
        self.assertNotIn("public_url", webapp)

    def test_without_the_switch_the_gateway_serves_only_the_api(self) -> None:
        self.assertNotIn("webapp", render(webui=False))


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
                for name in render(webui=True)["plugins"]["enabled"]
                for file in ("plugin.yaml", "__init__.py")
            },
        )


if __name__ == "__main__":
    unittest.main()
