from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-suitecrm"


def _ansible_jinja() -> Environment:
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.filters["bool"] = lambda value: (
        str(value).strip().lower() in {"1", "true", "yes", "on"}
    )
    env.filters["ternary"] = lambda value, yes, no: yes if value else no
    return env


def _app_debug(*, debug: bool, sso: bool, mode: str) -> bool:
    """
    Args:
        debug: the answer of lookup('debug').
        sso: SUITECRM_SSO_ENABLED.
        mode: compose_mode, the role's effective deploy mode.

    Returns:
        SUITECRM_APP_DEBUG as vars/main.yml resolves it.
    """

    def lookup(*terms: str) -> bool:
        if terms == ("debug",):
            return debug
        raise AssertionError(f"APP_DEBUG renders an unexpected lookup{terms}")

    expression = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["SUITECRM_APP_DEBUG"]
    return bool(
        _ansible_jinja().compile_expression(
            expression.strip().removeprefix("{{").removesuffix("}}")
        )(lookup=lookup, SUITECRM_SSO_ENABLED=sso, compose_mode=mode)
    )


def _env_app_debug(app_debug: bool) -> str:
    """
    Args:
        app_debug: SUITECRM_APP_DEBUG as vars/main.yml resolves it.

    Returns:
        The APP_DEBUG line env.j2 hands the container.
    """
    lines = [
        line
        for line in read_text(str(ROLE / "templates" / "env.j2")).splitlines()
        if line.startswith("APP_DEBUG=")
    ]
    if len(lines) != 1:
        raise AssertionError(
            f"expected one APP_DEBUG line in env.j2, found {len(lines)}"
        )
    return _ansible_jinja().from_string(lines[0]).render(SUITECRM_APP_DEBUG=app_debug)


class TestAppDebug(unittest.TestCase):
    def test_swarm_replicas_never_run_the_kernel_in_debug(self) -> None:
        self.assertFalse(_app_debug(debug=True, sso=False, mode="swarm"))

    def test_a_single_compose_container_follows_the_debug_switch(self) -> None:
        self.assertTrue(_app_debug(debug=True, sso=False, mode="compose"))
        self.assertFalse(_app_debug(debug=False, sso=False, mode="compose"))

    def test_saml_keeps_debug_off(self) -> None:
        self.assertFalse(_app_debug(debug=True, sso=True, mode="compose"))

    def test_a_swarm_container_starts_with_debug_off(self) -> None:
        self.assertEqual(
            _env_app_debug(_app_debug(debug=True, sso=False, mode="swarm")),
            "APP_DEBUG=0",
        )

    def test_a_compose_container_in_debug_starts_with_debug_on(self) -> None:
        self.assertEqual(
            _env_app_debug(_app_debug(debug=True, sso=False, mode="compose")),
            "APP_DEBUG=1",
        )


if __name__ == "__main__":
    unittest.main()
