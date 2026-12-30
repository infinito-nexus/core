from __future__ import annotations

import unittest

from ansible.plugins.filter.core import regex_replace
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

TASK_FILE = PROJECT_ROOT / "roles/web-app-wordpress/tasks/utils/install/plugin.yml"


def pinned_version(release: str, catalog: str) -> str:
    """
    Args:
        release: the ``version`` the addon declares.
        catalog: the ``update.catalog`` the addon declares.

    Returns:
        The ``wp_plugin_pinned_version`` the install contract renders.
    """
    tasks = load_yaml_any(str(TASK_FILE), default_if_missing=[])
    normalise = next(t for t in tasks if "Normalise the install contract" in t["name"])
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["regex_replace"] = regex_replace
    env.globals["lookup"] = lambda *_terms: release
    return env.from_string(
        normalise["ansible.builtin.set_fact"]["wp_plugin_pinned_version"]
    ).render(
        application_id="web-app-wordpress",
        plugin_name="mcp-adapter",
        wp_plugin_catalog=catalog,
    )


class TestInstallDecision(unittest.TestCase):
    def test_the_pin_is_compared_without_its_tag_prefix(self):
        for release, catalog, pinned in (
            ("v0.5.0", "github-releases", "0.5.0"),
            ("0.5.0", "github-releases", "0.5.0"),
            ("v0.5.0", "wordpress.org", ""),
        ):
            with self.subTest(release=release, catalog=catalog):
                self.assertEqual(pinned_version(release, catalog), pinned)


if __name__ == "__main__":
    unittest.main()
