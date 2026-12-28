from __future__ import annotations

import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.dotenv import dotenv_quote
from utils.cache.files import PROJECT_ROOT

ROOMS = "!a:example.org,!b:example.org"


def render(mode: str, rooms: str) -> dict[str, str]:
    """Args:
        mode: value of HERMES_MATRIX_E2EE_MODE.
        rooms: value of HERMES_MATRIX_FREE_RESPONSE_ROOMS.

    Returns:
        The rendered KEY=VALUE pairs.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.globals["lookup"] = lambda name, *_terms: (
        {"target": "/x"} if name == "volume" else ""
    )
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = dotenv_quote
    env.filters["path_join"] = "/".join
    text = env.get_template("roles/web-app-hermes/templates/env.j2").render(
        application_id="web-app-hermes",
        HOST_TIMEZONE="UTC",
        HERMES_PORT_INTERNAL=1,
        HERMES_CONFIG_CONTAINER_PATH="/opt/data/config.yaml",
        HERMES_API_SERVER_KEY="",
        HERMES_WEBUI_ENABLED=False,
        HERMES_LITELLM_ENABLED=False,
        HERMES_MCP_SERVERS=[],
        HERMES_MATRIX_E2EE_MODE=mode,
        HERMES_MATRIX_RECOVERY_KEY_OUTPUT_FILE="/opt/data/key.txt",
        HERMES_MATRIX_FREE_RESPONSE_ROOMS=rooms,
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


class TestMatrix(unittest.TestCase):
    def test_off_still_renders_an_explicit_mode(self) -> None:
        values = render("off", "")
        self.assertEqual('"off"', values["MATRIX_E2EE_MODE"])
        self.assertNotIn("MATRIX_RECOVERY_KEY_OUTPUT_FILE", values)

    def test_auto_leaves_the_mode_to_the_seed_hook(self) -> None:
        values = render("auto", "")
        self.assertNotIn("MATRIX_E2EE_MODE", values)
        self.assertEqual('"auto"', values["HERMES_MATRIX_E2EE_MODE"])

    def test_the_container_gets_the_rooms_for_the_hook(self) -> None:
        self.assertEqual(
            f'"{ROOMS}"', render("required", ROOMS)["MATRIX_FREE_RESPONSE_ROOMS"]
        )


if __name__ == "__main__":
    unittest.main()
