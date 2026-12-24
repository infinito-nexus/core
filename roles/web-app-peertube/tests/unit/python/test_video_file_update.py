from __future__ import annotations

import unittest

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FunctionLoader,
    select_autoescape,
)

from plugins.filter.dotenv import dotenv_quote
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-peertube"
SETTING = "services.peertube.video_file.update.enabled"
VARIABLE = "PEERTUBE_VIDEO_FILE_UPDATE_ENABLED"


def declared_default() -> bool:
    services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    return services["peertube"]["video_file"]["update"]["enabled"]


def rendered_variable(setting: bool) -> str:
    """
    Args:
        setting: the value the inventory resolves for ``SETTING``.

    Returns:
        The value ``env.j2`` hands to the container for ``VARIABLE``.
    """

    def lookup(kind, *args):
        if kind == "config" and args[-1] == SETTING:
            return setting
        if kind == "email":
            return {"enabled": False, "from": "peertube@example.test"}
        if kind == "objstore" and args[-1] == "enabled":
            return False
        return "stub"

    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"env.j2": read_text(str(ROLE / "templates/env.j2"))}),
                FunctionLoader(lambda _name: ""),
            ]
        ),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["to_json"] = str
    env.filters["regex_replace"] = lambda value, *_args: value
    env.filters["dotenv_quote"] = dotenv_quote
    context = {"application_id": "web-app-peertube", "lookup": lookup}
    role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    context[VARIABLE] = env.from_string(role_vars[VARIABLE]).render(context)
    rendered = env.get_template("env.j2").render(context)
    pairs = (line.partition("=") for line in rendered.splitlines())
    return {key: value for key, _, value in pairs}[VARIABLE]


class TestVideoFileUpdate(unittest.TestCase):
    def test_replacing_a_video_file_is_on_by_default(self) -> None:
        self.assertIs(declared_default(), True)

    def test_the_setting_reaches_the_container_as_a_json_boolean(self) -> None:
        for setting, expected in ((True, "true"), (False, "false")):
            with self.subTest(setting=setting):
                self.assertEqual(rendered_variable(setting), expected)


if __name__ == "__main__":
    unittest.main()
