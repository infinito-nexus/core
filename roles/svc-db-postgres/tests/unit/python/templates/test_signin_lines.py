# covers: roles/svc-db-postgres/meta/services.yml roles/svc-db-postgres/vars/main.yml roles/svc-db-postgres/templates/compose.yml.j2
from __future__ import annotations

import re
import unittest
from itertools import pairwise

from jinja2 import ChainableUndefined, DictLoader, Environment, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/svc-db-postgres"
VERSION = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))["postgres"]["version"]
CLIENT = "203.0.113.50"
FORGED = "eve\n2026-12-24 13:00:00.000 UTC [1] 203.0.113.9 LOG:  connection"
SERVER_ESCAPES = {
    "%m": "2026-12-24 13:18:52.184 UTC",
    "%p": "82",
    "%q": "",
    "%h": CLIENT,
}
CLIENT_ESCAPES = {"%u": FORGED, "%d": FORGED, "%a": FORGED}
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


def _lookup(
    kind: str, _application_id: str = "", path: str = "", **_options: object
) -> object:
    if kind != "config":
        return ""
    node = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
    for part in path.removeprefix("services.").split("."):
        node = node[part]
    return node


def resolved(environment: Environment, version: str) -> dict[str, str]:
    """
    Args:
        environment: what renders the values.
        version: the major version of the server.

    Returns:
        Every ``POSTGRES_LOG_*`` of ``vars/main.yml`` with its value.
    """
    return {
        name: environment.from_string(value).render(
            application_id="svc-db-postgres", POSTGRES_VERSION_MAJOR=version
        )
        for name, value in load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN)).items()
        if name.startswith("POSTGRES_LOG_")
    }


def renderer() -> Environment:
    environment = Environment(
        loader=DictLoader(
            {**INCLUDES, "compose": read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))}
        ),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    environment.globals["lookup"] = _lookup
    environment.filters["bool"] = bool
    return environment


def settings(version: str) -> dict[str, str]:
    """
    Args:
        version: the major version of the server.

    Returns:
        ``{name: value}`` of the settings of every ``-c name=value`` of the rendered ``compose.yml.j2``.
    """
    environment = renderer()
    values = resolved(environment, version)
    rendered = environment.get_template("compose").render(**values)
    command = load_yaml_str(rendered)["services"]["postgres"]["command"]
    return dict(
        value.split("=", 1) for flag, value in pairwise(command) if flag == "-c"
    )


def prefix() -> str:
    return re.sub(
        r"%.",
        lambda escape: {**SERVER_ESCAPES, **CLIENT_ESCAPES}[escape[0]],
        settings(VERSION)["log_line_prefix"],
    )


class TestTheSignInLine(unittest.TestCase):
    def test_the_address_of_the_client_stands_before_the_message(self) -> None:
        self.assertEqual(f"{prefix()}FATAL:".split()[-2], CLIENT)

    def test_no_text_of_the_client_stands_in_the_prefix(self) -> None:
        self.assertNotIn(FORGED, prefix())

    def test_a_cluster_logs_its_sign_ins_like_a_single_server(self) -> None:
        environment = renderer()
        values = resolved(environment, VERSION)
        tuning = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))["POSTGRES_TUNING"]
        cluster = {
            name: environment.from_string(value).render(**values)
            for name, value in tuning.items()
            if name.startswith("log_")
        }
        single = {
            name: value
            for name, value in settings(VERSION).items()
            if name.startswith("log_")
        }
        self.assertEqual(single, cluster)


if __name__ == "__main__":
    unittest.main()
