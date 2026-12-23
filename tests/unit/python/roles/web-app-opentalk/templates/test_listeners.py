"""OpenTalk's broker and recorder listen on every family of their network."""

from __future__ import annotations

import re
import tomllib
import unittest
from collections import defaultdict
from types import SimpleNamespace

from jinja2 import DictLoader, Environment, select_autoescape

from tests.utils.templating import as_lookup, bind_any
from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-opentalk"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
    "roles/sys-svc-container/templates/deploy.yml.j2": "",
}
PORT = 11511
TIMEOUT = "-rabbit consumer_timeout 30000"
DISTRIBUTION = "-proto_dist inet6_tcp"


def _render(template: str, dual: bool) -> str:
    """One template of the role.

    Args:
        template: its path below the role.
        dual: whether the role network is dual-stack.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters["bool"] = bool
    plugins = defaultdict(
        lambda: lambda *_terms, **_options: [""],
        bind_any=bind_any(dual),
        volume=lambda *_terms, **_options: [SimpleNamespace(target="/livekit.yaml")],
    )
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        plugins[name](*terms, **options)
    )
    return env.from_string(read_text(str(ROLE / template))).render(
        application_id=ROLE.name,
        IS_COMPOSE_MODE=True,
        OPENTALK_RECORDER_HTTP_PORT=PORT,
    )


def _broker(dual: bool) -> dict[str, str]:
    return dict(
        re.findall(
            r'^      (RABBITMQ_\w+): "(.*)"$',
            _render(ROLE_FILE_TEMPL_COMPOSE, dual),
            re.MULTILINE,
        )
    )


def _recorder(dual: bool) -> str:
    return _render("templates/recorder.toml.j2", dual)


class TestTheBrokerDistributionFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_arguments(self) -> None:
        self.assertEqual(
            {"RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS": TIMEOUT}, _broker(dual=False)
        )

    def test_a_dual_stack_network_moves_server_and_tools_to_ipv6(self) -> None:
        self.assertEqual(
            {
                "RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS": f"{TIMEOUT} {DISTRIBUTION}",
                "RABBITMQ_CTL_ERL_ARGS": DISTRIBUTION,
            },
            _broker(dual=True),
        )


class TestTheRecorderFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_default_address(self) -> None:
        self.assertIn(f"\n[http]\nport = {PORT}\n", _recorder(dual=False))

    def test_a_dual_stack_network_is_served_on_both_families(self) -> None:
        http = tomllib.loads(_recorder(dual=True))["http"]
        self.assertEqual(("::", PORT), (http["addr"], http["port"]))


if __name__ == "__main__":
    unittest.main()
