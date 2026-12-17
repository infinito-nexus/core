# covers: plugins/__init__.py plugins/filter/__init__.py plugins/filter/mcp/tool_server_connections.py
import importlib
import unittest

plugin_module = importlib.import_module("plugins.filter.mcp.tool_server_connections")
mcp_tool_server_connections = plugin_module.mcp_tool_server_connections


class TestMcpToolServerConnections(unittest.TestCase):
    def test_empty_input_yields_no_connections(self):
        self.assertEqual(mcp_tool_server_connections([]), [])

    def test_none_input_yields_no_connections(self):
        self.assertEqual(mcp_tool_server_connections(None), [])

    def test_server_becomes_an_mcp_bearer_connection(self):
        result = mcp_tool_server_connections(
            [
                {
                    "id": "web-app-homeassistant",
                    "url": "http://homeassistant:8123/api/mcp",
                    "token": "secret",
                    "auth": "bearer_token",
                    "transport": "streamable-http",
                }
            ]
        )

        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertEqual(entry["url"], "http://homeassistant:8123/api/mcp")
        self.assertEqual(entry["path"], "")
        self.assertEqual(entry["type"], "mcp")
        self.assertEqual(entry["auth_type"], "bearer")
        self.assertEqual(entry["key"], "secret")
        self.assertFalse(
            entry["config"]["enable"],
            "an entry with no grant must not be served: OpenWebUI reads empty grants "
            "as every administrator, which is wider than the role's mcp group",
        )
        self.assertEqual(entry["config"]["access_grants"], [])
        self.assertEqual(entry["info"]["id"], "web-app-homeassistant")

    def test_a_known_group_enables_the_entry_with_exactly_that_grant(self):
        """This is what survives a restart.

        ``ENABLE_PERSISTENT_CONFIG=false`` makes the env authoritative on every
        start, so whatever this filter renders is the state Open WebUI comes
        back with. Only when the grant travels in the env does a bare container
        restart restore a served, correctly scoped connection instead of a
        disabled one that waits for the next deploy.
        """
        result = mcp_tool_server_connections(
            [
                {
                    "id": "web-app-homeassistant",
                    "url": "http://homeassistant:8123/api/mcp",
                    "token": "secret",
                    "auth": "bearer_token",
                }
            ],
            {"web-app-homeassistant": "grp-42"},
        )

        entry = result[0]
        self.assertTrue(entry["config"]["enable"])
        self.assertEqual(
            entry["config"]["access_grants"],
            [
                {
                    "principal_type": "group",
                    "principal_id": "grp-42",
                    "permission": "read",
                }
            ],
        )

    def test_another_providers_group_does_not_enable_this_one(self):
        result = mcp_tool_server_connections(
            [
                {
                    "id": "web-app-homeassistant",
                    "url": "http://homeassistant:8123/api/mcp",
                    "token": "secret",
                    "auth": "bearer_token",
                }
            ],
            {"web-app-gitea": "grp-42"},
        )

        entry = result[0]
        self.assertFalse(
            entry["config"]["enable"],
            "a group id belonging to a different provider must not open this "
            "one; the grant is per application, not per deployment",
        )
        self.assertEqual(entry["config"]["access_grants"], [])

    def test_an_empty_group_id_counts_as_unknown(self):
        result = mcp_tool_server_connections(
            [
                {
                    "id": "web-app-homeassistant",
                    "url": "http://homeassistant:8123/api/mcp",
                    "token": "secret",
                    "auth": "bearer_token",
                }
            ],
            {"web-app-homeassistant": "   "},
        )

        entry = result[0]
        self.assertFalse(entry["config"]["enable"])
        self.assertEqual(entry["config"]["access_grants"], [])

    def test_no_connection_is_offered_to_every_signed_in_user(self):
        result = mcp_tool_server_connections(
            [
                {
                    "id": "web-app-baserow",
                    "url": "http://baserow/mcp/key/sse",
                    "token": "secret",
                    "auth": "app_password",
                },
                {
                    "id": "web-app-homeassistant",
                    "url": "http://homeassistant:8123/api/mcp",
                    "token": "secret",
                    "auth": "bearer_token",
                },
            ]
        )

        self.assertEqual(len(result), 2)
        for entry in result:
            self.assertNotIn("access_control", entry["config"])
            self.assertEqual(entry["config"]["access_grants"], [])

    def test_entry_without_url_is_dropped(self):
        self.assertEqual(
            mcp_tool_server_connections(
                [{"id": "x", "url": "", "token": "t", "auth": "bearer_token"}]
            ),
            [],
        )

    def test_entry_without_id_is_dropped(self):
        self.assertEqual(
            mcp_tool_server_connections(
                [{"id": "", "url": "http://a/mcp", "auth": "bearer_token"}]
            ),
            [],
        )

    def test_basic_auth_server_is_skipped(self):
        self.assertEqual(
            mcp_tool_server_connections(
                [
                    {
                        "id": "web-app-jenkins",
                        "url": "http://jenkins:8080/mcp-server/mcp",
                        "token": "t",
                        "auth": "basic_auth",
                    }
                ]
            ),
            [],
        )

    def test_every_discovered_server_is_kept(self):
        result = mcp_tool_server_connections(
            [
                {
                    "id": "a",
                    "url": "http://a/mcp",
                    "token": "1",
                    "auth": "bearer_token",
                },
                {
                    "id": "b",
                    "url": "http://b/mcp",
                    "token": "2",
                    "auth": "app_password",
                },
            ]
        )
        self.assertEqual([e["info"]["id"] for e in result], ["a", "b"])

    def test_oidc_server_becomes_a_keyless_system_oauth_connection(self):
        entry = mcp_tool_server_connections(
            [{"id": "a", "url": "http://a/mcp", "token": "deploy", "auth": "oidc"}]
        )[0]
        self.assertEqual(entry["auth_type"], "system_oauth")
        self.assertEqual(entry["key"], "")


if __name__ == "__main__":
    unittest.main()
