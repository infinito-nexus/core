# covers: roles/web-app-moodle/README.md roles/web-app-moodle/files/Dockerfile roles/web-app-moodle/vars/main.yml
from __future__ import annotations

import re
import unittest

from ansible.plugins.filter.core import path_join
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-moodle"
FOLDER_ARGUMENT = re.compile(r"^ARG (MOODLE_\w+)_PLUGIN_RELPATH$", re.MULTILINE)
SWITCH_ARGUMENT = re.compile(r"^ARG (MOODLE_\w+)_ENABLED$", re.MULTILINE)
SETTING = re.compile(r"lookup\('config', application_id, '([^']+)'\)")
ROW = re.compile(
    r"^\| `\w+` \| `(?P<folder>public/[^`]+)` \| `?(?P<switch>[^`|]+?)`? \|$",
    re.MULTILINE,
)


def _shipped() -> dict[str, str]:
    """
    Returns:
        The folder of every plugin the Dockerfile adds, mapped to the setting
        that switches it on, or to ``always`` where the build asks for none.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    environment.filters["path_join"] = path_join
    values = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))

    def rendered(text: str) -> str:
        while "{{" in text:
            text = environment.from_string(text).render(values)
        return text

    dockerfile = read_text(str(ROLE / "files/Dockerfile"))
    switched = set(SWITCH_ARGUMENT.findall(dockerfile))
    return {
        rendered(values[f"{plugin}_PLUGIN_RELPATH"]): (
            SETTING.search(values[f"{plugin}_ENABLED"]).group(1)
            if plugin in switched
            else "always"
        )
        for plugin in FOLDER_ARGUMENT.findall(dockerfile)
    }


class TestShippedPlugins(unittest.TestCase):
    def test_the_readme_names_the_plugins_the_build_adds(self) -> None:
        named = {
            row["folder"]: row["switch"]
            for row in ROW.finditer(read_text(str(ROLE / "README.md")))
        }
        self.assertEqual(_shipped(), named)


if __name__ == "__main__":
    unittest.main()
