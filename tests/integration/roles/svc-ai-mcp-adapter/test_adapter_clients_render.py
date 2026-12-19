from __future__ import annotations

import json
import re
import unittest
from collections.abc import Mapping

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.applications import get_application_defaults
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.domains.default_primary import default_domain_primary
from utils.manager.credential_key import CREDENTIALS_KEY, SECRETS_KEY
from utils.roles.applications.mcp import (
    MCP_IMPLEMENTATION_ADAPTER,
    declared_mcp_consumers,
)
from utils.roles.applications.mcp_bearer import (
    adapter_auth,
    adapter_environment,
    adapter_providers,
)
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_DOMAIN = default_domain_primary()
_INCLUDE = PROJECT_ROOT / "roles/svc-ai-mcp-adapter/templates/environment.yml.j2"
_MODE = re.compile(r"^\{% set mcp_adapter_oidc = .+? %\}$", re.MULTILINE)
_CLIENTS = re.compile(
    r"^\s*ADAPTER_CLIENTS: \{\{ (.+?) \| to_json \| to_json", re.MULTILINE
)


def _base(provider: str) -> str:
    """Args:
        provider: an adapter-fronted role.

    Returns:
        The stub secret this test provisions as the provider's base bearer.
    """
    return f"{provider}-base-bearer"


def _trusted(value: object) -> object:
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, Mapping):
        return {k: _trusted(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_trusted(v) for v in value]
    return value


def _loaded(path: object) -> dict:
    data = load_yaml_any(str(path), default_if_missing={})
    return (
        {k: _trusted(v) for k, v in data.items()} if isinstance(data, Mapping) else {}
    )


def _group_vars_all() -> dict:
    loaded: dict = {}
    for path in sorted((PROJECT_ROOT / "group_vars/all").glob("*.yml")):
        loaded.update(_loaded(path))
    return loaded


def _with_base_bearers(applications: Mapping, providers: Mapping) -> dict:
    """Args:
        applications: the resolved applications map.
        providers: adapter role name to its ``meta/mcp.yml`` block.

    Returns:
        ``applications`` with each provider's declared bearer key set to its
        stub and every further adapter secret to a stub of its own.
    """
    stubbed = dict(applications)
    for provider, mcp in providers.items():
        config = stubbed[provider]
        secrets = dict(config.get(SECRETS_KEY) or {})
        secrets[CREDENTIALS_KEY] = {
            **(secrets.get(CREDENTIALS_KEY) or {}),
            **{key: f"{provider}-{key}" for key in adapter_environment(mcp).values()},
            mcp["credential"]["key"]: _base(provider),
        }
        stubbed[provider] = {**config, SECRETS_KEY: secrets}
    return stubbed


class TestAdapterClientsRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        defaults = get_application_defaults(roles_dir=PROJECT_ROOT / "roles")
        providers = adapter_providers()
        cls.providers = sorted(providers)
        cls.consumers = declared_mcp_consumers(
            {
                role: (config or {}).get("services")
                for role, config in defaults.items()
                if isinstance(config, Mapping)
            }
        )
        deployed = sorted({*cls.providers, *cls.consumers})
        cls.variables = {
            **_group_vars_all(),
            "applications": _with_base_bearers(defaults, providers),
            "group_names": deployed,
            "groups": {role: ["localhost"] for role in deployed},
            "RUNTIME": "dev",
            "ansible_search_path": [str(PROJECT_ROOT)],
            "playbook_dir": str(PROJECT_ROOT),
            "PRIMARY_DOMAIN": _DOMAIN,
            "DOMAIN_PRIMARY": _DOMAIN,
            "SYSTEM_EMAIL_DOMAIN": _DOMAIN,
        }
        cls.sidecars = {provider: cls._sidecar(provider) for provider in cls.providers}

    @classmethod
    def _render(
        cls, source: str, application_id: str, role_vars: Mapping | None = None
    ) -> str:
        templar = Templar(
            loader=DataLoader(),
            variables={
                **cls.variables,
                **(role_vars or {}),
                "application_id": application_id,
            },
        )
        return templar.template(trust_as_template(source))

    @classmethod
    def _sidecar(cls, provider: str) -> dict:
        """Args:
            provider: an adapter-fronted role.

        Returns:
            ``ADAPTER_BEARER`` as ``mcp_adapter_env`` hands it to the adapter's
            ``adapter.env``, the ``ADAPTER_CLIENTS`` the shared include renders
            for it, and whether it runs in ``oidc`` mode, its ``vars/main.yml``
            in scope.
        """
        role = PROJECT_ROOT / "roles" / provider
        include = read_text(str(_INCLUDE))
        (mode,) = _MODE.findall(include)
        (clients,) = _CLIENTS.findall(include)
        source = (
            f"{mode}{{{{ {{'clients': {clients}, "
            f"'oidc': mcp_adapter_oidc}} | to_json }}}}"
        )
        return {
            "base": cls._render(
                "{{ lookup('mcp_adapter_env', application_id).ADAPTER_BEARER }}",
                provider,
            ),
            **json.loads(
                cls._render(source, provider, _loaded(role / ROLE_FILE_VARS_MAIN))
            ),
        }

    def _handed(self, consumer: str) -> dict[str, str]:
        discovery = json.loads(
            self._render("{{ lookup('mcp_servers') | to_json }}", consumer)
        )
        return {entry["id"]: entry["token"] for entry in discovery["selected"]}

    def _probe(self) -> dict:
        return json.loads(self._render("{{ lookup('e2e_cli') | to_json }}", ""))

    def test_every_sidecar_starts_with_its_provisioned_base(self) -> None:
        for provider, sidecar in self.sidecars.items():
            with self.subTest(provider=provider):
                self.assertEqual(_base(provider), sidecar["base"])

    def test_discovery_tells_clients_which_providers_an_adapter_fronts(self) -> None:
        servers = json.loads(
            self._render(
                "{{ lookup('roles_with_service', 'mcp', topic='mcp', "
                "direction='server', scope='deployment') | to_json }}",
                self.providers[0],
            )
        )
        implementations = {
            entry["id"]: entry.get("implementation") for entry in servers
        }
        for provider in self.providers:
            with self.subTest(provider=provider):
                self.assertEqual(
                    MCP_IMPLEMENTATION_ADAPTER, implementations.get(provider)
                )

    def test_every_handed_token_authenticates_at_its_sidecar(self) -> None:
        auth = adapter_auth()
        pairs = [
            (consumer, provider, token)
            for consumer in self.consumers
            for provider, token in self._handed(consumer).items()
            if provider in self.sidecars
            and (
                not self.sidecars[provider]["oidc"]
                or consumer in self.sidecars[provider]["clients"]
            )
        ]
        probe = self._probe()
        self.assertTrue(probe["runs"])
        pairs += [
            (
                probe["role"],
                provider,
                self._render(
                    "{{ lookup('mcp_client_bearer', application_id, "
                    "lookup('e2e_cli').role) }}",
                    provider,
                ),
            )
            for provider in self.providers
            if not self.sidecars[provider]["oidc"]
        ]
        self.assertTrue(pairs, "no client selects an adapter-fronted provider")
        for consumer, provider, token in pairs:
            sidecar = self.sidecars[provider]
            with self.subTest(consumer=consumer, provider=provider):
                self.assertEqual(
                    consumer,
                    auth.authorize_consumer(
                        sidecar["base"], sidecar["clients"], f"Bearer {token}"
                    ),
                )

    def test_no_sidecar_admits_a_client_mcp_servers_does_not_select(self) -> None:
        selected = {consumer: self._handed(consumer) for consumer in self.consumers}
        probe = self._probe()
        for provider, sidecar in self.sidecars.items():
            selecting = [c for c, ids in selected.items() if provider in ids]
            with self.subTest(provider=provider):
                if sidecar["oidc"]:
                    self.assertLessEqual(set(sidecar["clients"]), set(selecting))
                    self.assertNotIn(probe["role"], sidecar["clients"])
                else:
                    self.assertEqual(
                        sorted([*selecting, probe["role"]]), sidecar["clients"]
                    )


if __name__ == "__main__":
    unittest.main()
