# MCP Service Block 🔌

A role declares `meta/mcp.yml` when it actually serves or consumes MCP. The file is a capability descriptor, not a service entry: no single role provides MCP, so the service registry cannot pair provider and consumer, and the `mcp_consumer` flag in `meta/services.yml` does it instead. Vocabulary lives in [`utils/roles/applications/mcp.py`](../../../../../utils/roles/applications/mcp.py); the hard lint is [`test_mcp_schema.py`](../../../../../tests/lint/ansible/services/mcp/server/test_mcp_schema.py).

`classification` is required and is one of `native_server`, `native_client`, `native_both`, `plugin_server`, `sidecar_server`, `adapter_server`. A role that cannot serve declares no `mcp` block at all.

## Server shape

```yaml
mcp:
  bond: 1
  classification: native_server
  direction: server            # server | client | both
  transport: sse               # streamable_http | sse
  exposure: internal           # internal | public
  auth: app_password           # oidc | app_password | basic_auth | bearer_token | upstream_session | none
  auth_subject: service_account  # user | service_account | administrator | none
  implementation: native       # native | plugin | sidecar | adapter | external
  credential:
    owner: mcp-web-app-example # a dedicated non-login identity, never `administrator`
    source: token_store        # token_store | credentials
    key: web-app-example
  endpoint:
    service_key: example       # names a service entry in the same file
    path: /mcp
    port_key: http             # resolves under that service's ports.local or ports.internal
    host_header: true          # optional; set it when the endpoint sits behind the role's own vhost
  tools:
    read_only_default: true
    mutating_tools_enabled: false
```

`exposure: public` additionally requires a complete `limits` block.

The owner stays non-login. When the provider's LDAP realm must find it to accept its token, declare it in `meta/users.yml` with `accounts: [directory]`: a password-less LDAP entry without Keycloak account, see [users.md](../../../artefact/files/plugins/lookup/users.md).

## Client shape

A client declares what it can present instead of what it serves:

```yaml
mcp:
  classification: native_client
  direction: client
  implementation: native
  supported_transports: [streamable_http, sse]
  supported_auths: [bearer_token, app_password, upstream_session]
```

A client-only block MUST NOT declare an `endpoint`.

## Adapter shape

`implementation: adapter` requires `classification: adapter_server` and a pinned, hash-checked contract:

```yaml
  adapter:
    type: openapi_allowlist    # see below
    image: registry.example.invalid/infinito-mcp-adapter
    version: 1.2.3
    digest: sha256:0123456789abcdef
    upstream_api_version: v1
    specification_path: roles/web-app-example/files/mcp/openapi-v1.json
    specification_sha256: sha256:fedcba9876543210
  limits:
    request_bytes: 65536
    response_bytes: 1048576
    timeout_seconds: 15
    concurrent_requests: 4
    page_size: 100
    result_items: 500
    stream_seconds: 300
  tools:
    allowlist: [example_search, example_get]
    schema_sha256: sha256:abcdef0123456789
    read_only_default: true
    mutating_tools_enabled: false
```

`type` is one of `openapi_allowlist`, `graphql_allowlist`, `named_query`, `s3_prefix`, `prometheus_readonly`, `n8n_workflow`, `resource_readonly`. `graphql_allowlist`, `named_query`, `s3_prefix` and `resource_readonly` additionally require a non-empty `adapter.scope` naming the exact buckets, prefixes, collections or queries reachable. `openapi_allowlist` and `graphql_allowlist` require a checked-in `specification_path` under the role's own `files/`.

## Rules

- `classification` is required and MUST be deployable; all MCP-specific fields MUST be literals (only `enabled`/`shared` may carry Jinja).
- `enabled`/`shared` are omitted. [`utils/cache/applications.py`](../../../../../utils/cache/applications.py) derives both from the admitted clients as `"{{ '<client>' in group_names or … }}"`, and `false` when no client is admitted, so a surface is reachable exactly while a peer that uses it is deployed. Write either key to override that: a value in `meta/variants.yml` wins over one in `meta/mcp.yml`, and both win over the derivation. Do not hand-write a `group_names` gate: it is a second source for the derived fact and drifts when an edge changes.
- `direction: server | both` requires `auth`, `credential`, a complete `endpoint`, and at least one admitted client.
- Admission lives in `meta/services.yml`, not here. A client sets `services.<own-entity>.mcp_consumer: true` in its own role; a provider refuses one by setting `mcp_consumer: false` on that client's entry. [`test_mcp_consumer_services_entry.py`](../../../../../tests/lint/ansible/services/mcp/consumer/test_mcp_consumer_services_entry.py) requires every provider to carry a `"{{ '<client>' in group_names }}"`-gated entry for every declared client, so a round plans provider and client together.
- `credential.owner` MUST NOT be `administrator`. Two providers resolving to the same owner and secret abort discovery.
- `auth: none` requires `exposure: internal`.
- `auth_subject: service_account | administrator` requires an explicit `tools.mutating_tools_enabled: false`.
- `auth_subject: user` or `auth: oidc` requires a `delegation` block; see [delegation.md](mcp/delegation.md).
- `endpoint.service_key` MUST name a service in the same file; `endpoint.port_key` MUST resolve under its `ports.local` or `ports.internal`.
- Suppress a finding with `# nocheck: mcp-schema` (file head = whole file, on/above a line = that finding).

## Public exposure

`exposure: public` puts the endpoint on the role's own vhost, so it inherits routing through the shared proxy and TLS from the platform certificate. The body size and the read timeout of its path come from the role's `meta/mcp.yml`: `limits.request_bytes` and `limits.stream_seconds`.

The proxy also limits how much one client address can ask of the path a public endpoint declares. [zones.conf.j2](../../../../../roles/sys-svc-proxy/templates/mcp/zones.conf.j2) gives each role its own request zone and connection zone and sets the request rate. [directives.conf.j2](../../../../../roles/sys-svc-proxy/templates/mcp/directives.conf.j2) sets the burst, which is how far a client may run ahead of that rate, and the number of requests it may have in progress at once. All three numbers are `limits.concurrent_requests` from the role's `meta/mcp.yml`: with `4`, a client gets 4 requests per second on average, may run ahead by 4 requests, and may have 4 requests in progress at once. A request beyond the burst, or beyond the number in progress, is answered with status `429`.

[vhost.conf.j2](../../../../../roles/sys-svc-proxy/templates/mcp/vhost.conf.j2) includes the directives for an endpoint that is enabled, declares `exposure: public` and sits behind no SSO proxy ACL. `web-app-moodle` and `web-app-wordpress` declare `exposure: public`. Their tasks write the zones through [mcp_edge_limits.yml](../../../../../roles/sys-svc-webserver-core/tasks/utils/mcp_edge_limits.yml) before the vhost refers to them. The limits count per client address, so clients behind one address share them, all addresses together have no cap, and they replace no sign-in.

Prefer `exposure: internal`. A client inside the container network reaches the endpoint without any of this.

## Why stdio is not deployed

`transport` accepts `streamable_http` and `sse` only. A stdio MCP server is a local process the client spawns, so it inherits the client container's filesystem and network with no endpoint to authenticate, no proxy to route through, and nothing for a probe to reach. Every property the other rules rely on (`auth`, `exposure`, `endpoint`) is undefined for it. Clients that support stdio are pinned away from it in their own role: Flowise sets `CUSTOM_MCP_PROTOCOL=sse` so no flow can spawn a command.

## Client discovery

Clients do not read the server list directly. [`lookup('mcp_servers')`](../../../../../plugins/lookup/mcp_servers.py) computes the intersection of the provider's admitted clients, resolved by `derive_allowed_consumers` in [`utils/roles/applications/mcp.py`](../../../../../utils/roles/applications/mcp.py), with the calling client's `supported_transports` and `supported_auths`, resolves each provider's declared credential, and returns:

```yaml
MCP_DISCOVERY: "{{ lookup('mcp_servers') }}"
MCP_DISCOVERED_SERVERS: "{{ MCP_DISCOVERY.selected }}"
MCP_REJECTED_SERVERS: "{{ MCP_DISCOVERY.rejected }}"
```

Every rejected entry carries a stable `reason`: `consumer_not_allowed`, `transport_unsupported`, `auth_unsupported`, `credential_missing` or `endpoint_unreachable`.

A computed key in the role's meta, such as the source of an enforced `meta/forms.yml` field, calls `lookup('mcp_servers', credentials=false)` instead. It resolves no credential, and each selected entry keeps only `id`, `url`, `auth`, `transport`, `tools` and `mutating`, so no token reaches the applications payload, `lookup('form_values', ...)` or the drift report. The task that writes the servers into the client joins each token from the task-time `lookup('mcp_servers')` under `no_log`; the [`mcp_with_credentials`](../../../../../plugins/filter/mcp/credentials.py) filter does that join, and `mcp_held` turns what a client holds back into the shape of the form for the drift report.

## RBAC

Reaching a tool server is a distinct grant from using the application, carried by the provider's `mcp` RBAC role. `mcp` is application-scoped: it is granted through `application_roles`, never through the unscoped `roles` list, so granting it on one application grants it nowhere else.

```yaml
users:
  alice:
    application_roles:
      web-app-baserow: [mcp]
```

## See Also

- Service metadata basics: [base.md](base.md)
- User delegation audit: [delegation.md](mcp/delegation.md)
