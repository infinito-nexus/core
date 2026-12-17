# covers: roles/svc-ai-mcp-adapter/files/python/auth.py
from __future__ import annotations

import hashlib
import hmac
import unittest
from unittest.mock import patch

from utils.roles.applications import mcp_bearer
from utils.roles.applications.mcp import MCP_IMPLEMENTATION_ADAPTER
from utils.roles.e2e_cli import E2E_CLI_ROLE


class TestClientBearer(unittest.TestCase):
    def test_adapter_bearer_is_the_hmac_of_the_consumer(self):
        expected = hmac.new(b"base", b"web-app-hermes", hashlib.sha256).hexdigest()
        self.assertEqual(
            expected,
            mcp_bearer.client_bearer(
                "base", MCP_IMPLEMENTATION_ADAPTER, "web-app-hermes"
            ),
        )

    def test_consumers_get_different_bearers(self):
        first = mcp_bearer.client_bearer("base", MCP_IMPLEMENTATION_ADAPTER, "a")
        second = mcp_bearer.client_bearer("base", MCP_IMPLEMENTATION_ADAPTER, "b")
        self.assertNotEqual(first, second)
        self.assertNotIn("base", (first, second))

    def test_other_implementations_keep_the_token(self):
        for implementation in ("native", "sidecar", None):
            with self.subTest(implementation=implementation):
                self.assertEqual(
                    "base", mcp_bearer.client_bearer("base", implementation, "a")
                )

    def test_unresolved_token_stays_empty(self):
        self.assertEqual(
            "", mcp_bearer.client_bearer("", MCP_IMPLEMENTATION_ADAPTER, "a")
        )


class TestAdapterClients(unittest.TestCase):
    def test_probe_joins_only_while_the_play_runs_it(self):
        with patch.object(
            mcp_bearer, "derive_allowed_consumers", return_value=["z-app", "a-app"]
        ):
            self.assertEqual(
                sorted(["a-app", "z-app", E2E_CLI_ROLE]),
                mcp_bearer.adapter_clients("provider", {}, True),
            )
            self.assertEqual(
                ["a-app", "z-app"], mcp_bearer.adapter_clients("provider", {}, False)
            )


if __name__ == "__main__":
    unittest.main()
