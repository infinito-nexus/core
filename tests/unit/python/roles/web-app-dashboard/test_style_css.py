# covers: roles/web-app-dashboard/** tests/unit/*/roles/web-app-dashboard/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-front-inj-design/templates/css/default.css.j2
"""The dashboard stylesheet paints port-ui's frame and accents in the corporate design."""

from __future__ import annotations

import functools
import re
import unittest

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

DESIGN_TEMPLATES = "roles/sys-front-inj-design/templates/css"
PRIMARY = "var(--design-primary)"
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_RULE = re.compile(r"(?P<selectors>[^{}]+)\{(?P<body>[^{}]*)\}")
_DECLARATION = re.compile(r"(?P<property>[-\w]+)\s*:\s*(?P<value>[^;]+);")


@functools.cache
def _design_defaults() -> str:
    """
    Returns:
        The default design stylesheet, rendered once.
    """
    return (
        Environment(
            loader=DictLoader(
                {
                    f"{DESIGN_TEMPLATES}/default.css.j2": read_text(
                        str(PROJECT_ROOT / DESIGN_TEMPLATES / "default.css.j2")
                    ),
                    f"{DESIGN_TEMPLATES}/tokens.css.j2": "",
                }
            ),
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
        )
        .get_template(f"{DESIGN_TEMPLATES}/default.css.j2")
        .render()
    )


def declarations(css: str) -> dict[str, dict[str, str]]:
    """Map every selector of *css* to the declarations its rules set.

    Args:
        css: a flat stylesheet without nested at-rules.

    Returns:
        ``{selector: {property: value}}``, later rules overriding earlier ones.
    """
    result: dict[str, dict[str, str]] = {}
    for rule in _RULE.finditer(_COMMENT.sub("", css)):
        body = {
            match.group("property"): match.group("value").strip()
            for match in _DECLARATION.finditer(rule.group("body"))
        }
        for selector in rule.group("selectors").split(","):
            result.setdefault(" ".join(selector.split()), {}).update(body)
    return result


class TestDashboardAccents(unittest.TestCase):
    def test_the_badge_accents_take_the_primary_through_bootstrap(self) -> None:
        root = declarations(_design_defaults())[":root"]
        self.assertEqual(root["--bs-primary"], PRIMARY)
        self.assertEqual(root["--bs-primary-rgb"], "var(--design-primary-rgb)")


if __name__ == "__main__":
    unittest.main()
