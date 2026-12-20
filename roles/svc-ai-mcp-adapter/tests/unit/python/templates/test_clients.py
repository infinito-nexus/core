# covers: roles/svc-ai-mcp-adapter/** roles/svc-ai-mcp-adapter/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import json
import re
import unittest

from jinja2 import ChainableUndefined, Environment, FunctionLoader

from utils.cache.files import read_text
from utils.roles.applications.mcp_bearer import adapter_providers
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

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


class TestAdapterClients(unittest.TestCase):
    def test_every_sidecar_is_started_with_its_own_providers_clients(self):
        providers = sorted(adapter_providers())
        self.assertTrue(providers, "no adapter provider found")
        for provider in providers:
            with self.subTest(provider=provider):
                self.assertEqual([admitted(provider)], rendered_clients(provider))


if __name__ == "__main__":
    unittest.main()
