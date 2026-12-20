from __future__ import annotations

MCP_ADAPTER_TYPES = frozenset(
    {
        "openapi_allowlist",
        "graphql_allowlist",
        "named_query",
        "s3_prefix",
        "prometheus_readonly",
        "n8n_workflow",
        "resource_readonly",
        "category_allowlist",
        "mcp_passthrough",
    }
)

MCP_UPSTREAM_MCP_ADAPTER_TYPES = frozenset({"mcp_passthrough"})

MCP_SCOPED_ADAPTER_TYPES = frozenset(
    {"graphql_allowlist", "named_query", "s3_prefix", "resource_readonly"}
)

MCP_SPECIFICATION_ADAPTER_TYPES = frozenset({"openapi_allowlist", "graphql_allowlist"})

MCP_ADAPTER_KEYS = frozenset(
    {
        "type",
        "upstream_api_version",
        "upstream_network",
        "specification_path",
        "specification_sha256",
        "scope",
        "upstream_transport",
        "upstream_path",
        "upstream_credential",
        "environment",
        "oidc",
    }
)

MCP_ADAPTER_REQUIRED_KEYS = frozenset({"type"})

MCP_ADAPTER_BEARER_ENV = "ADAPTER_BEARER"
MCP_ADAPTER_UPSTREAM_KEY_ENV = "ADAPTER_UPSTREAM_KEY"
MCP_ADAPTER_ENVIRONMENT_NAMES = frozenset(
    {MCP_ADAPTER_UPSTREAM_KEY_ENV, "ADAPTER_UPSTREAM_PATH_KEY"}
)
