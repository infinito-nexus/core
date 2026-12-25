from __future__ import annotations

import json
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

TEMPLATES = PROJECT_ROOT / "roles/web-app-hermes/templates"


def render(location: str, language: str) -> dict:
    """Args:
        location: value of HERMES_BOT_DESKTOP_LOCATION.
        language: value of HERMES_SPEECH_LANGUAGE.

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
        HERMES_SPEECH_LANGUAGE=language,
        HERMES_SPEECH_MODEL="small",
    )
    return load_yaml_str(text)


class TestBotDesktopLocation(unittest.TestCase):
    def test_the_declared_location_reaches_the_agent_config(self) -> None:
        for location in ("auto", "terminal", "gateway"):
            with self.subTest(location=location):
                self.assertEqual(
                    {"placement": location}, render(location, "")["bot_desktop"]
                )


class TestSpeech(unittest.TestCase):
    def test_an_empty_language_is_written_so_that_hermes_detects_it(self) -> None:
        for language in ("", "de"):
            with self.subTest(language=language):
                self.assertEqual(
                    {"language": language, "local": {"model": "small"}},
                    render("auto", language)["stt"],
                )


if __name__ == "__main__":
    unittest.main()
