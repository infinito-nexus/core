"""Funkwhale's API listens on every family of its role network."""

from __future__ import annotations

import shlex
import unittest
from collections import defaultdict

from jinja2 import DictLoader, Environment, select_autoescape

from tests.utils.templating import as_lookup, bind_any
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/web-app-funkwhale" / ROLE_FILE_TEMPL_COMPOSE
PORT = 5000
WORKERS = 4
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


def _api_command(dual: bool) -> list[str]:
    """The arguments the ``api`` container is started with.

    Args:
        dual: whether the role network is dual-stack.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    plugins = defaultdict(
        lambda: lambda *_terms, **_options: [""],
        bind_any=bind_any(dual),
    )
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        plugins[name](*terms, **options)
    )
    rendered = env.from_string(read_text(str(TEMPLATE))).render(
        application_id="web-app-funkwhale",
        FUNKWHALE_DOCKER_API_PORT=PORT,
        FUNKWHALE_WEB_WORKERS=WORKERS,
    )
    api = rendered.partition("\n  api:\n")[2].partition("\n  front:\n")[0]
    commands = [
        line.strip() for line in api.splitlines() if line.strip().startswith("command:")
    ]
    if len(commands) != 1:
        raise AssertionError(f"the api service has {len(commands)} commands")
    return shlex.split(load_yaml_str(commands[0])["command"])


class TestApiFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_start_of_the_image(self) -> None:
        self.assertEqual(["gunicorn"], _api_command(dual=False))

    def test_a_dual_stack_network_is_served_on_both_families(self) -> None:
        self.assertEqual(
            [
                "env",
                "gunicorn",
                "config.asgi:application",
                "--workers",
                str(WORKERS),
                "--worker-class",
                "uvicorn.workers.UvicornWorker",
                "--bind",
                f"[::]:{PORT}",
            ],
            _api_command(dual=True),
        )


if __name__ == "__main__":
    unittest.main()
