import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-atmo"


def _yaml(relative: str):
    return load_yaml_str(read_text(str(ROLE / relative)))


def _render(expression: str, **variables) -> str:
    """
    Args:
        expression: a Jinja string from the role's YAML.
        variables: the variables it renders with.

    Returns:
        The rendered string.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool
    return environment.from_string(expression).render(**variables)


class TestServicesContract(unittest.TestCase):
    def setUp(self):
        self.services = _yaml(ROLE_FILE_META_SERVICES)
        self.vars = _yaml(ROLE_FILE_VARS_MAIN)

    def test_bridge_is_gated_on_both_partner_roles(self):
        enabled = self.services["bridge"]["enabled"]
        for partners, expected in (
            ((), "False"),
            (("web-app-mobilizon",), "False"),
            (("web-app-bluesky",), "False"),
            (("web-app-mobilizon", "web-app-bluesky"), "True"),
        ):
            with self.subTest(partners=partners):
                self.assertEqual(
                    _render(enabled, group_names=["web-app-atmo", *partners]),
                    expected,
                )
        for value in (True, False):
            with self.subTest(configured=value):
                self.assertEqual(
                    _render(
                        self.vars["ATMO_BRIDGE_ENABLED"],
                        application_id="web-app-atmo",
                        lookup=lambda *terms, value=value: {
                            ("config", "web-app-atmo", "services.bridge.enabled"): value
                        }[terms],
                    ),
                    str(value),
                )


if __name__ == "__main__":
    unittest.main()
