# covers: ansible.cfg meta/distros.yml plugins/filter/value_generator.py roles/**
from __future__ import annotations

import importlib.util
import unittest

import jinja2

from utils import PROJECT_ROOT as REPO_ROOT
from utils.cache.users import get_user_defaults

SHELL_SAFE = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
RENDERS = 32


def _filters() -> dict:
    path = REPO_ROOT / "plugins" / "filter" / "value_generator.py"
    spec = importlib.util.spec_from_file_location("_fallback_value_generator", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()


class TestFallbackUserPassword(unittest.TestCase):
    def test_keycloak_bootstrap_fallback_renders_without_a_config_expression(
        self,
    ) -> None:
        template = get_user_defaults(roles_dir=REPO_ROOT / "roles")[
            "keycloak_bootstrap"
        ]["password"]
        environment = jinja2.Environment(autoescape=False)  # noqa: S701 - renders a password, not HTML
        environment.filters.update(_filters())

        for _ in range(RENDERS):
            rendered = environment.from_string(template).render()
            self.assertNotIn("$", rendered)
            self.assertRegex(rendered, SHELL_SAFE)


if __name__ == "__main__":
    unittest.main()
