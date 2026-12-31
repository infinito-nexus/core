# covers: roles/svc-db-openldap/meta/services.yml roles/svc-db-openldap/vars/main.yml roles/svc-db-openldap/templates/env.j2
from __future__ import annotations

import unittest

from jinja2 import ChainableUndefined, DictLoader, Environment, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/svc-db-openldap"
LEVELS = {"stats": 256, "stats2": 512}


def log_mask(*, debug: bool) -> int:
    """
    Args:
        debug: what the role's ``debug`` lookup returns.

    Returns:
        The bit mask slapd builds from ``LDAP_LOG_LEVEL``.
    """

    def lookup(kind: str, _application_id: str = "", path: str = "") -> object:
        if kind == "debug":
            return debug
        node = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
        for part in path.removeprefix("services.").split("."):
            node = node[part]
        return node

    environment = Environment(
        loader=DictLoader(
            {
                "roles/sys-svc-container/templates/env.j2": "",
                "env": read_text(str(ROLE / "templates/env.j2")),
            }
        ),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    environment.globals["lookup"] = lookup
    environment.filters["bool"] = bool
    constant = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))["OPENLDAP_LOG_LEVEL"]
    rendered = environment.get_template("env").render(
        OPENLDAP_LOG_LEVEL=environment.from_string(constant).render()
    )
    values = dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)
    return sum(LEVELS[name] for name in values["LDAP_LOG_LEVEL"].split(","))


class TestTheBindLines(unittest.TestCase):
    def test_binds_are_logged_in_both_modes(self) -> None:
        for debug in (False, True):
            with self.subTest(debug=debug):
                self.assertTrue(log_mask(debug=debug) & LEVELS["stats"])


if __name__ == "__main__":
    unittest.main()
