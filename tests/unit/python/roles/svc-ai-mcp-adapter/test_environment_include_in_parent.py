from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from pathlib import Path

import yaml
from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar, trust_as_template

from plugins.lookup.container_extra_hosts import LookupModule as ExtraHosts
from tests.lint.ansible.services.test_mcp_adapter_env_rendered import (
    AGENT_POLICIES,
    AUDIENCE_PREFIX,
    CONFIG,
    INCLUDE,
    PROJECT_ROOT,
    PROVIDER_VALUES,
    RBAC,
    STATIC_CLIENTS,
    TOR_ORIGIN,
    ai_var,
    oidc_client,
    rbac_group_path,
)
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str

PARENT = f"""services:
  examplemcp:
    image: adapter
    {{% include '{INCLUDE}' %}}
    expose:
      - "8080"
"""
GATE = "{% if mcp_adapter_oidc %}\n"
TAIL = '{% endif %}\n{{ "\\n" }}\n'
NONE_GUARD = (
    "(mcp_adapter[mcp_adapter_upstream] if mcp_adapter[mcp_adapter_upstream] is not"
    " none else undef()) | mandatory(msg='mcp_adapter.' ~ mcp_adapter_upstream ~ '"
    " is None; leave the key out instead')"
)


def write_include(root: Path, text: str) -> None:
    """
    Args:
        root: the directory a variant of the include is resolved under.
        text: the variant's text.
    """
    path = root / INCLUDE
    path.parent.mkdir(parents=True)
    path.write_text(text)


class _Answer(LookupBase):
    """
    Args:
        answer: maps the lookup's terms and keyword arguments to its value.
    """

    def __init__(self, answer, **kwargs) -> None:
        super().__init__(**kwargs)
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(tuple(terms), kwargs)]


def _config(terms: tuple, _kwargs: dict):
    if terms[:2] in CONFIG:
        return CONFIG[terms[:2]]
    return terms[2]


STUBS = {
    "config": _config,
    "mcp_agent_policies": lambda _terms, _kwargs: AGENT_POLICIES,
    "mcp_adapter_clients": lambda _terms, _kwargs: list(STATIC_CLIENTS),
    "rbac_group_path": lambda _terms, kwargs: rbac_group_path(
        kwargs["application_id"], kwargs["role"]
    ),
}


def _get(name, *args, **kwargs):
    if name == "container_extra_hosts":
        return ExtraHosts(**kwargs)
    return _Answer(STUBS[name], **kwargs)


def adapter_service(
    mode: str,
    origin: str,
    include_root: Path = PROJECT_ROOT,
    values: dict = PROVIDER_VALUES,
):
    """
    Args:
        mode: the ``MCP_ADAPTER_AUTH_MODE`` the provider runs in.
        origin: the Keycloak origin ``OIDC.CLIENT`` is derived from.
        include_root: the directory the include is resolved under.
        values: the provider's ``mcp_adapter`` mapping.

    Returns:
        The adapter service of a provider-shaped parent rendered through
        Ansible's templar with the options ``stack_host_template`` sets, or
        ``None`` when the result is not YAML.
    """
    variables = {
        "mcp_adapter": dict(values),
        "application_id": "web-app-example",
        "MCP_ADAPTER_AUTH_MODE": mode,
        "MCP_ADAPTER_AUDIENCE_PREFIX": AUDIENCE_PREFIX,
        "MCP_TEST_RUNTIME": True,
        "MCP_TEST_CONSUMER": ai_var("MCP_TEST_CONSUMER"),
        "MCP_CONTRACT_CLIENT_ID": ai_var("MCP_CONTRACT_CLIENT_ID"),
        "MCP_CONTRACT_CLIENT_ENABLED": False,
        "OIDC": {"CLIENT": oidc_client(origin)},
        "RBAC": RBAC,
        "DEPLOYMENT_MODE": "compose",
    }
    templar = Templar(loader=DataLoader(), variables=variables).copy_with_new_env(
        searchpath=[str(include_root)]
    )
    with unittest.mock.patch.object(lookup_loader, "get", side_effect=_get):
        text = templar.template(
            trust_as_template(PARENT),
            overrides={"trim_blocks": True, "lstrip_blocks": True},
        )
    try:
        return load_yaml_str(text)["services"]["examplemcp"]
    except yaml.YAMLError:
        return None


class TestIncludeInParent(unittest.TestCase):
    def test_the_parent_keeps_its_next_key_in_both_modes(self) -> None:
        for mode in ("bearer", "oidc"):
            with self.subTest(mode=mode):
                service = adapter_service(mode, "https://auth.example")
                self.assertEqual(["8080"], service["expose"])
                self.assertNotIn("extra_hosts", service)

    def test_on_tor_the_adapter_pins_keycloak_and_keeps_its_next_key(self) -> None:
        service = adapter_service("oidc", TOR_ORIGIN)
        self.assertEqual(["8080"], service["expose"])
        self.assertEqual(["keycloakexample.onion:host-gateway"], service["extra_hosts"])

    def test_negative_control_an_include_ending_on_a_bare_lookup_breaks_it(
        self,
    ) -> None:
        source = read_text(str(PROJECT_ROOT / INCLUDE))
        gate = source.rindex(GATE)
        bare = source[:gate] + source[gate + len(GATE) : source.rindex(TAIL)]
        with tempfile.TemporaryDirectory() as root:
            write_include(Path(root), bare)
            for origin in ("https://auth.example", TOR_ORIGIN):
                with self.subTest(origin=origin):
                    service = adapter_service("oidc", origin, Path(root))
                    self.assertTrue(service is None or "expose" not in service)

    def test_a_none_upstream_value_fails_the_render(self) -> None:
        values = {**PROVIDER_VALUES, "ADAPTER_UPSTREAM_KEY": None}
        for mode in ("bearer", "oidc"):
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex(AnsibleError, "ADAPTER_UPSTREAM_KEY is None"),
            ):
                adapter_service(mode, "https://auth.example", values=values)

    def test_negative_control_an_unguarded_none_renders_as_a_string(self) -> None:
        source = read_text(str(PROJECT_ROOT / INCLUDE))
        unguarded = source.replace(NONE_GUARD, "mcp_adapter[mcp_adapter_upstream]")
        self.assertNotEqual(source, unguarded)
        values = {**PROVIDER_VALUES, "ADAPTER_UPSTREAM_KEY": None}
        with tempfile.TemporaryDirectory() as root:
            write_include(Path(root), unguarded)
            service = adapter_service(
                "bearer", "https://auth.example", Path(root), values
            )
        self.assertEqual("None", service["environment"]["ADAPTER_UPSTREAM_KEY"])


if __name__ == "__main__":
    unittest.main()
