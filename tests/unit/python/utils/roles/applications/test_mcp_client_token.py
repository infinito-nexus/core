# covers: roles/svc-ai-mcp-adapter/files/python/auth.py
from __future__ import annotations

import hashlib
import hmac
import unittest

from utils.roles.applications.mcp import MCP_IMPLEMENTATION_ADAPTER, client_token
from utils.roles.applications.mcp_bearer import adapter_auth


class TestClientToken(unittest.TestCase):
    def test_adapter_bearer_is_the_hmac_of_the_consumer(self):
        expected = hmac.new(b"base", b"web-app-hermes", hashlib.sha256).hexdigest()
        self.assertEqual(
            expected,
            client_token(MCP_IMPLEMENTATION_ADAPTER, "base", "web-app-hermes"),
        )

    def test_the_adapter_image_derives_the_same_bearer(self):
        self.assertEqual(
            adapter_auth().consumer_bearer("base", "web-app-hermes"),
            client_token(MCP_IMPLEMENTATION_ADAPTER, "base", "web-app-hermes"),
        )

    def test_consumers_get_different_bearers(self):
        first = client_token(MCP_IMPLEMENTATION_ADAPTER, "base", "a")
        second = client_token(MCP_IMPLEMENTATION_ADAPTER, "base", "b")
        self.assertNotEqual(first, second)
        self.assertNotIn("base", (first, second))

    def test_other_implementations_keep_the_token(self):
        for implementation in ("native", "sidecar", None):
            with self.subTest(implementation=implementation):
                self.assertEqual("base", client_token(implementation, "base", "a"))

    def test_unresolved_token_stays_empty(self):
        self.assertEqual("", client_token(MCP_IMPLEMENTATION_ADAPTER, "", "a"))


if __name__ == "__main__":
    unittest.main()
