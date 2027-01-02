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

    def test_the_mirror_is_gated_on_both_partner_roles(self):
        enabled = self.services["nodered"]["syncs"]["atmo-mobilizon"]["enabled"]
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

    def test_the_timer_moves_only_with_its_switch_on_and_no_dry_run(self):
        for engine, switch, dry_run, moved in (
            (True, True, False, "True"),
            (False, True, False, "False"),
            (True, False, False, "False"),
            (True, True, True, "False"),
        ):
            values = {
                "services.nodered.enabled": engine,
                "services.nodered.syncs.atmo-timer.enabled": switch,
                "services.nodered.syncs.atmo-timer.dry_run": dry_run,
            }
            with self.subTest(engine=engine, switch=switch, dry_run=dry_run):
                rendered = _render(
                    self.vars["ATMO_TIMER_IN_NODERED"],
                    application_id="web-app-atmo",
                    lookup=lambda _kind, _role, key, values=values: values[key],
                )
                self.assertEqual(rendered, moved)


if __name__ == "__main__":
    unittest.main()
