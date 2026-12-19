# covers: ansible.cfg plugins/lookup/mcp_client_bearer.py roles/svc-ai-mcp-adapter/files/python/auth.py utils/__init__.py utils/cache/__init__.py utils/cache/yaml.py utils/manager/__init__.py utils/manager/credential_key.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/mcp.py utils/roles/applications/mcp_bearer.py utils/roles/categories.py utils/roles/e2e_cli.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
"""Unit tests for ``plugins/lookup/mcp_client_bearer.py``.

The sub-lookups are stubbed so the tests stay hermetic: what matters is that
the source declared in ``mcp.credential`` decides which secret comes back, and
that a provider fronted by an adapter never answers with the token its upstream
principal holds.
"""

from __future__ import annotations

import importlib.util
import unittest
from typing import ClassVar
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

from . import PROJECT_ROOT


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(name, str(PROJECT_ROOT / relative))
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _load_module():
    return _load("lookup_mcp_client_bearer", "plugins/lookup/mcp_client_bearer.py")


ADAPTER_AUTH = _load(
    "adapter_auth_round_trip", "roles/svc-ai-mcp-adapter/files/python/auth.py"
)


class _DummyTemplar:
    def __init__(self):
        self.available_variables = {}


class TestMcpClientBearerLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def _run(
        self,
        terms,
        credential,
        role_credentials=None,
        users=None,
        implementation="native",
    ):
        lookup = self.mod.LookupModule()
        lookup._templar = _DummyTemplar()
        lookup._loader = MagicMock()

        class _StubConfig:
            def run(self, terms_, variables=None, **kwargs):
                if terms_[1] == "mcp.credential":
                    return [credential]
                if terms_[1] == "mcp.implementation":
                    return [implementation]
                return [role_credentials if role_credentials is not None else {}]

        class _StubUsers:
            def run(self, terms_, variables=None, **kwargs):
                return [users if users is not None else {}]

        def _dispatch(name, **_kwargs):
            return _StubConfig() if name == "config" else _StubUsers()

        with patch.object(self.mod.lookup_loader, "get", side_effect=_dispatch):
            return lookup.run(terms, variables={})

    ADAPTER_CREDENTIAL: ClassVar[dict[str, str]] = {
        "owner": "mcp-web-app-gitea",
        "source": "credentials",
        "key": "mcp_bearer",
    }

    def test_the_adapter_accepts_the_bearer_only_from_its_consumer(self):
        (bearer,) = self._run(
            ["web-app-gitea", "web-app-openwebui"],
            self.ADAPTER_CREDENTIAL,
            role_credentials={"mcp_bearer": "adapter-secret"},
            users={"tokens": {"web-app-gitea": "upstream-pat"}},
            implementation="adapter",
        )
        self.assertEqual(
            "web-app-openwebui",
            ADAPTER_AUTH.authorize_client(
                "adapter-secret", ["web-app-openwebui"], f"Bearer {bearer}"
            ),
        )
        with self.assertRaises(PermissionError):
            ADAPTER_AUTH.authorize_client(
                "adapter-secret", ["web-app-hermes"], f"Bearer {bearer}"
            )

    def test_each_consumer_of_an_adapter_gets_its_own_bearer(self):
        bearers = {
            consumer: self._run(
                ["web-app-gitea", consumer],
                self.ADAPTER_CREDENTIAL,
                role_credentials={"mcp_bearer": "adapter-secret"},
                implementation="adapter",
            )[0]
            for consumer in ("web-app-openwebui", "test-e2e-cli")
        }
        self.assertEqual(2, len(set(bearers.values())))
        self.assertNotIn("adapter-secret", bearers.values())

    def test_a_native_provider_answers_with_the_stored_token(self):
        credential = {
            "owner": "mcp-web-app-nextcloud",
            "source": "token_store",
            "key": "web-app-nextcloud",
        }
        for implementation in ("native", "plugin"):
            with self.subTest(implementation=implementation):
                self.assertEqual(
                    ["stored-token"],
                    self._run(
                        ["web-app-nextcloud", "web-app-openwebui"],
                        credential,
                        users={"tokens": {"web-app-nextcloud": "stored-token"}},
                        implementation=implementation,
                    ),
                )

    def test_an_adapter_without_a_secret_yet_reads_empty(self):
        self.assertEqual(
            [""],
            self._run(
                ["web-app-gitea", "test-e2e-cli"],
                self.ADAPTER_CREDENTIAL,
                implementation="adapter",
            ),
        )

    def test_an_undeclared_credential_raises(self):
        with self.assertRaises(AnsibleError):
            self._run(["web-app-gitea", "test-e2e-cli"], None)

    def test_a_missing_consumer_raises(self):
        for terms in ([], ["web-app-gitea"], ["web-app-gitea", " "]):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                self._run(terms, {})


if __name__ == "__main__":
    unittest.main()
