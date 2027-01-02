# covers: roles/svc-ai-mcp-adapter/** roles/svc-ai-mcp-adapter/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import json
import re
import unittest

from jinja2 import (
    ChainableUndefined,
    Environment,
    FunctionLoader,
    select_autoescape,
)

from tests.utils.templating import as_lookup, bind_any
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.applications.mcp_bearer import adapter_providers
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

MACRO = "roles/svc-ai-mcp-adapter/templates/clients.yml.j2"
RENDERED = re.compile(r"^\s*ADAPTER_CLIENTS:\s*(.+)$", re.MULTILINE)


class Lenient(ChainableUndefined):
    def __bool__(self):
        return True

    def __call__(self, *_args, **_kwargs):
        return self

    def __lt__(self, _other):
        return True

    __gt__ = __le__ = __ge__ = __lt__


class Filters(dict):
    def __contains__(self, _name):
        return True

    def get(self, name, default=None):
        return super().get(name, lambda value, *_a, **_k: value)

    def __getitem__(self, name):
        return self.get(name)


def admitted(provider: str) -> list[str]:
    """Args:
        provider: the role the stubbed ``mcp_adapter_clients`` was asked for.

    Returns:
        A list no other provider's lookup returns.
    """
    return [provider, f"{provider}-client"]


def rendered_clients(provider: str) -> list[list[str]]:
    """Args:
        provider: the adapter-fronted role whose compose is rendered.

    Returns:
        Every ``ADAPTER_CLIENTS`` value the compose renders, decoded.
    """

    def lookup(name, *terms, **_kwargs):
        if name == "mcp_adapter_clients":
            return admitted(*terms)
        return Lenient()

    def source(name):
        if name.startswith(f"roles/{provider}/") or "svc-ai-mcp-adapter" in name:
            return read_text(str(PROJECT_ROOT / name))
        return ""

    environment = Environment(
        loader=FunctionLoader(source),
        undefined=Lenient,
        autoescape=False,  # noqa: S701 - renders a compose YAML file, not markup
    )
    environment.filters = Filters(
        to_json=lambda value, **_k: json.dumps(value, default=str)
    )
    environment.tests = Filters()
    environment.globals["lookup"] = lookup
    rendered = environment.get_template(
        f"roles/{provider}/{ROLE_FILE_TEMPL_COMPOSE}"
    ).render(application_id=provider)
    return [json.loads(json.loads(value)) for value in RENDERED.findall(rendered)]


def rendered_environment(dual: bool) -> str:
    """Args:
        dual: whether the provider's network is dual-stack.

    Returns:
        A sidecar's ``environment`` block that holds the macro alone.
    """

    def lookup(name, *terms, **options):
        if name == "bind_any":
            return as_lookup(bind_any(dual)(*terms, **options))
        return admitted(*terms)

    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        keep_trailing_newline=True,
        lstrip_blocks=True,
        trim_blocks=True,
    )
    environment.filters["to_json"] = json.dumps
    environment.globals["lookup"] = lookup
    return environment.from_string(
        read_text(str(PROJECT_ROOT / MACRO))
        + "    environment:\n      {{ adapter_clients() }}\n      ADAPTER_PORT: '1'\n"
    ).render(application_id="web-app-fider")


class TestAdapterHost(unittest.TestCase):
    def test_an_ipv4_network_adds_no_line(self):
        clients = json.dumps(json.dumps(admitted("web-app-fider")))
        self.assertEqual(
            f"    environment:\n      ADAPTER_CLIENTS: {clients}\n      ADAPTER_PORT: '1'\n",
            rendered_environment(dual=False),
        )

    def test_a_dual_stack_network_opens_one_socket_for_both_families(self):
        environment = load_yaml_str(rendered_environment(dual=True))["environment"]
        self.assertEqual("::", environment["ADAPTER_HOST"])
        self.assertEqual("1", environment["ADAPTER_PORT"])
        self.assertEqual(
            admitted("web-app-fider"), json.loads(environment["ADAPTER_CLIENTS"])
        )


class TestAdapterClients(unittest.TestCase):
    def test_every_sidecar_is_started_with_its_own_providers_clients(self):
        providers = sorted(adapter_providers())
        self.assertTrue(providers, "no adapter provider found")
        for provider in providers:
            with self.subTest(provider=provider):
                self.assertEqual([admitted(provider)], rendered_clients(provider))


if __name__ == "__main__":
    unittest.main()
