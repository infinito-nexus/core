from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from jinja2 import Environment, StrictUndefined

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = "web-app-postmarks"
ROLE_DIR = Path(PROJECT_ROOT) / "roles" / ROLE


def _ansible_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"y", "yes", "true", "on", "1"}
    return bool(value)


class TestPostmarksSiteName(unittest.TestCase):
    variables: ClassVar[dict] = load_yaml(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))

    def _site_name(self, design_enabled) -> str:
        """Render POSTMARKS_SITE_NAME against stubbed lookups.

        Args:
            design_enabled: what ``lookup('config', ..., 'services.design.enabled')`` answers.

        Returns:
            The rendered value, where ``lookup('design', ...)`` resolves the label
            ``Bookmarks Hub`` and the README name ``Postmarks``.
        """
        answers = {
            "config": design_enabled,
            "design": {"label": "Bookmarks Hub", "name": "Postmarks"},
        }
        env = Environment(undefined=StrictUndefined, autoescape=True)
        env.filters["bool"] = _ansible_bool
        env.globals["lookup"] = lambda name, *_terms: answers[name]
        return env.from_string(self.variables["POSTMARKS_SITE_NAME"]).render(
            application_id=ROLE
        )

    def test_an_enabled_design_names_the_site_by_its_label(self) -> None:
        self.assertEqual(self._site_name(True), "Bookmarks Hub")

    def test_a_disabled_design_names_the_site_by_the_role_name(self) -> None:
        self.assertEqual(self._site_name(False), "Postmarks")


if __name__ == "__main__":
    unittest.main()
