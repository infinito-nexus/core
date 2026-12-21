# covers: plugins/lookup/mcp_adapter_env.py utils/__init__.py utils/cache/__init__.py utils/cache/yaml.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/mcp.py utils/roles/applications/mcp_adapter.py utils/roles/applications/mcp_bearer.py utils/roles/categories.py utils/roles/e2e_cli.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
from __future__ import annotations

import importlib.util
import unittest
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

from . import PROJECT_ROOT

PROVIDER = "web-app-provider"
SOURCE = "credentials"
BEARER_KEY = "mcp_bearer"
CREDENTIALS = {"mcp_bearer": "bearer-1", "mcp_endpoint_key": "path-1"}


def _load_module():
    path = PROJECT_ROOT / "plugins/lookup/mcp_adapter_env.py"
    spec = importlib.util.spec_from_file_location("lookup_mcp_adapter_env", str(path))
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _mcp(*, source: str, key: str, **adapter) -> dict:
    """
    Args:
        source: ``mcp.credential.source``.
        key: ``mcp.credential.key``.
        adapter: the ``mcp.adapter`` block.

    Returns:
        A provider's ``mcp`` block.
    """
    return {
        "credential": {"owner": f"mcp-{PROVIDER}", "source": source, "key": key},
        "adapter": {"type": "mcp_passthrough", **adapter},
    }


class TestMcpAdapterEnvLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def _run(self, terms, mcp):
        lookup = self.mod.LookupModule()
        lookup._templar = MagicMock(available_variables={})
        lookup._loader = MagicMock()
        read = []

        class _StubConfig:
            def run(self, terms_, variables=None, **kwargs):
                application_id, path = terms_
                read.append(application_id)
                if path == "mcp":
                    return [mcp]
                return [CREDENTIALS[path.removeprefix("secrets.credentials.")]]

        with patch.object(self.mod.lookup_loader, "get", return_value=_StubConfig()):
            result = lookup.run(terms, variables={})
        self.assertEqual({PROVIDER}, set(read))
        return result

    def test_the_bearer_comes_from_the_declared_credential_key(self):
        self.assertEqual(
            [{"ADAPTER_BEARER": "bearer-1"}],
            self._run([PROVIDER], _mcp(source=SOURCE, key=BEARER_KEY)),
        )

    def test_each_declared_environment_entry_reads_its_credential(self):
        mcp = _mcp(
            source=SOURCE,
            key=BEARER_KEY,
            environment={"ADAPTER_UPSTREAM_PATH_KEY": "mcp_endpoint_key"},
        )
        self.assertEqual(
            [{"ADAPTER_BEARER": "bearer-1", "ADAPTER_UPSTREAM_PATH_KEY": "path-1"}],
            self._run([PROVIDER], mcp),
        )

    def test_a_credential_outside_the_role_credentials_raises(self):
        with self.assertRaises(AnsibleError):
            self._run([PROVIDER], _mcp(source="token_store", key=BEARER_KEY))

    def test_an_undeclared_bearer_key_raises(self):
        with self.assertRaises(AnsibleError):
            self._run([PROVIDER], _mcp(source=SOURCE, key=""))

    def test_zero_or_too_many_terms_raise(self):
        for terms in ([], [PROVIDER, "extra"], ["   "]):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                self._run(terms, _mcp(source=SOURCE, key=BEARER_KEY))


if __name__ == "__main__":
    unittest.main()
