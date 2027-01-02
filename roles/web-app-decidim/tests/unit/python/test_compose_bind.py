"""Decidim's Puma listens on every family of its role network."""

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

TEMPLATE = PROJECT_ROOT / "roles/web-app-decidim" / ROLE_FILE_TEMPL_COMPOSE
PORT = 3000
PUMA = ["bundle", "exec", "puma", "-C", "config/puma.rb"]
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


def _puma(dual: bool) -> list[str]:
    """The arguments the container starts Puma with.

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
        config=lambda *_terms, **_options: [PORT],
    )
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        plugins[name](*terms, **options)
    )
    rendered = env.from_string(read_text(str(TEMPLATE))).render(
        application_id="web-app-decidim"
    )
    line = next(
        line.strip()
        for line in rendered.splitlines()
        if line.strip().startswith("command:")
    )
    script = shlex.split(load_yaml_str(line)["command"])[-1]
    return shlex.split(script.rpartition("; exec ")[2])


class TestPumaFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_bind_of_the_image(self) -> None:
        self.assertEqual(PUMA, _puma(dual=False))

    def test_a_dual_stack_network_is_served_on_both_families(self) -> None:
        self.assertEqual([*PUMA, "-b", f"tcp://[::]:{PORT}"], _puma(dual=True))


if __name__ == "__main__":
    unittest.main()
