# covers: ansible.cfg plugins/lookup/mcp_client_bearer.py roles/svc-ai-mcp-adapter/files/python/auth.py utils/__init__.py utils/cache/__init__.py utils/cache/yaml.py utils/manager/__init__.py utils/manager/credential_key.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/mcp.py utils/roles/applications/mcp_bearer.py utils/roles/categories.py utils/roles/e2e_cli.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
"""Unit tests for ``plugins/lookup/mcp_client_bearer.py``.

The sub-lookups are stubbed so the tests stay hermetic: what matters is that
the source declared in ``mcp.credential`` decides which secret comes back, that
a provider fronted by an adapter never answers with the token its upstream
principal holds, and that an adapter's own bearer never reaches a client.
"""

from __future__ import annotations

import importlib.util
import unittest
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

from . import PROJECT_ROOT

ADAPTER_CREDENTIAL = {
    "owner": "mcp-web-app-gitea",
    "source": "credentials",
    "key": "mcp_bearer",
}
CONSUMER = "test-e2e-cli"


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
        implementation="adapter",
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

    def _adapter_bearer(self, consumer):
        return self._run(
            ["web-app-gitea", consumer],
            ADAPTER_CREDENTIAL,
            role_credentials={"mcp_bearer": "adapter-secret"},
            users={"tokens": {"web-app-gitea": "upstream-pat"}},
        )[0]

    def test_an_adapter_never_hands_out_its_own_or_the_upstream_secret(self):
        self.assertNotIn(
            self._adapter_bearer(CONSUMER), ("", "adapter-secret", "upstream-pat")
        )

    def test_the_adapter_image_admits_the_bearer_the_client_is_handed(self):
        self.assertEqual(
            CONSUMER,
            ADAPTER_AUTH.authorize_consumer(
                "adapter-secret",
                ["web-app-openwebui", CONSUMER],
                f"Bearer {self._adapter_bearer(CONSUMER)}",
            ),
        )

    def test_the_adapter_accepts_the_bearer_only_from_its_consumer(self):
        bearer = self._adapter_bearer("web-app-openwebui")
        self.assertEqual(
            "web-app-openwebui",
            ADAPTER_AUTH.authorize_consumer(
                "adapter-secret", ["web-app-openwebui"], f"Bearer {bearer}"
            ),
        )
        with self.assertRaises(PermissionError):
            ADAPTER_AUTH.authorize_consumer(
                "adapter-secret", ["web-app-hermes"], f"Bearer {bearer}"
            )

    def test_each_consumer_of_an_adapter_gets_its_own_bearer(self):
        bearers = {
            consumer: self._adapter_bearer(consumer)
            for consumer in ("web-app-openwebui", CONSUMER)
        }
        self.assertEqual(2, len(set(bearers.values())))
        self.assertNotIn("adapter-secret", bearers.values())

    def test_negative_control_a_lookup_handing_out_the_base_is_refused(self):
        with patch.object(self.mod, "client_token", lambda _i, token, _c: token):
            handed = self._adapter_bearer(CONSUMER)
        with self.assertRaises(PermissionError):
            ADAPTER_AUTH.authorize_consumer(
                "adapter-secret", [CONSUMER], f"Bearer {handed}"
            )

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
                        ["web-app-nextcloud", CONSUMER],
                        credential,
                        users={"tokens": {"web-app-nextcloud": "stored-token"}},
                        implementation=implementation,
                    ),
                )

    def test_an_adapter_without_a_secret_yet_reads_empty(self):
        self.assertEqual(
            [""], self._run(["web-app-gitea", CONSUMER], ADAPTER_CREDENTIAL)
        )

    def test_an_undeclared_credential_raises(self):
        with self.assertRaises(AnsibleError):
            self._run(["web-app-gitea", CONSUMER], None)

    def test_a_missing_consumer_raises(self):
        for terms in ([], ["web-app-gitea"], ["web-app-gitea", " "]):
            for credential in (ADAPTER_CREDENTIAL, {}):
                with (
                    self.subTest(terms=terms, credential=credential),
                    self.assertRaises(AnsibleError),
                ):
                    self._run(terms, credential)


if __name__ == "__main__":
    unittest.main()
