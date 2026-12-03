# MCP User Delegation 🪪

`auth_subject: user` and `auth: oidc` claim that an MCP call executes with the
requesting end user's permissions. A `delegation:` block records the audit that
backs the claim; without it,
[`test_mcp_schema.py`](../../../../../../tests/lint/ansible/services/test_mcp_schema.py)
rejects the role.

## Declaring it

```yaml
mcp:
  auth: oidc
  auth_subject: user
  delegation:
    verified_version: 1.2.3
    source_url: https://example.invalid/project/tree/v1.2.3/path/to/auth
    refresh: true
    revocation: true
    audience_binding: true
```

All three booleans MUST be `true`, and `verified_version` MUST name the exact
tag or digest the source was read at. A newer upstream release is not evidence
for the deployed pin.

## Client audit

| Client | Pin | Delegation | Evidence |
|---|---|---|---|
| `web-app-openwebui` | 0.11.0 | capable | `ToolServerConnection.auth_type: system_oauth` resolves the caller's token through `oauth_manager.get_oauth_token(user.id, oauth_session_id)` and presents it as the Bearer |
| `web-app-hermes` | v2026.7.20 | incapable | [`config.yaml.j2`](../../../../../../roles/web-app-hermes/templates/config.yaml.j2) renders one static `Authorization` header per server; no user session exists at render time |
| `web-app-openclaw` | 2026.7.1 | incapable | [`openclaw.json.j2`](../../../../../../roles/web-app-openclaw/templates/openclaw.json.j2) renders one static `Authorization` header per server |
| `web-app-flowise` | 3.1.3 | incapable | Registry entries bind to a workspace and store one encrypted custom header, not a per-user token |

## Provider audit

| Provider | Pin | Delegation | Evidence |
|---|---|---|---|
| `web-app-baserow` | 2.3.1 | incapable | The endpoint authenticates a Baserow app password bound to the endpoint owner |
| `web-app-gitea` | sidecar | incapable | The sidecar authenticates a Gitea token |
| `web-app-gitlab` | 18.x | incapable | The endpoint authenticates a GitLab PAT or GitLab-issued OAuth token, not a platform OIDC access token |
| `web-app-homeassistant` | 2026.7 | incapable | The endpoint authenticates a Home Assistant long-lived access token |
| `web-app-jenkins` | plugin | incapable | The endpoint authenticates Jenkins basic auth |
| `web-app-mattermost` | plugin | incapable | The endpoint authenticates a Mattermost bot token |
| `web-app-moodle` | plugin | incapable | The endpoint authenticates a Moodle web-service token |
| `web-app-nextcloud` | ExApp | incapable | The endpoint authenticates a Nextcloud app password bound to one user |

No pair of a capable client and a capable provider exists at the current pins,
so every provider declares `auth_subject: service_account`.

## The renderable path

`svc-ai-mcp-adapter` authenticates its callers in one of two modes, chosen by
`ADAPTER_AUTH_MODE` from the shared
[`environment.yml.j2`](../../../../../../roles/svc-ai-mcp-adapter/templates/environment.yml.j2):

- `oidc`, the default for every adapter provider while `web-app-keycloak` is
  deployed (an inventory host, narrowed to an ephemeral run's closure like
  `lookup('mcp_servers')`), unless the provider opts out with the literal
  `mcp.adapter.oidc: false` (`MCP_ADAPTER_OIDC_PROVIDERS`):
  [`oidc.py`](../../../../../../roles/svc-ai-mcp-adapter/files/python/oidc.py)
  verifies the caller's Keycloak access token. It checks the RS256 signature
  against the realm JWKS, `iss`, `aud` containing the adapter's own audience
  `mcp-adapter-<application_id>`, `exp` and `nbf` with 30 s leeway,
  `typ: Bearer`, and `azp` against an explicit client list:
  `ADAPTER_OIDC_AZP` (the `agent-broker` client, plus `mcp-contract-test`
  while `MCP_CONTRACT_CLIENT_ENABLED` holds) and `ADAPTER_OIDC_AGENTS`
  (agent client to the one account it speaks for, accepted only with an
  `owner` claim). No client is trusted by its name. The token MUST also list
  the provider's `/roles/<application_id>/mcp` group, else the adapter answers
  `403`. A token for another adapter's audience is refused.
- `bearer`, without Keycloak: no user identity exists in this mode.

In both modes a client that can only render a static header presents a
consumer bearer of its own, `HMAC-SHA256(ADAPTER_BEARER, <client
application_id>)` of
[requirement 136](../../../../../requirements/136-mcp-adapter-per-consumer-bearers.md),
and the adapter admits exactly the clients `ADAPTER_CLIENTS` lists: in `oidc`
mode the deployed admitted clients whose `supported_auths` lack `oidc`. The
provider's own `ADAPTER_BEARER` authenticates nobody.

Audiences are separate per hop: an Open WebUI token names only
`agent-broker`, so no token the broker accepts is accepted by an adapter,
and a token of the `agent-broker` client itself names no adapter either.
`ADAPTER_OIDC_AGENTS` stays empty until the agent-identity stage of
[requirement 142](../../../../../requirements/142-personal-assistant-zero-trust-agents.md)
provisions agent clients.

In both modes the adapter never forwards the caller's `Authorization` header
upstream; it presents the provider's own credential.

Until the broker exchanges a user token for an adapter's own audience, no
client holds a user token an adapter accepts, so no provider declares
`auth: oidc` with `auth_subject: user` yet. The rendering rules for that
future surface stay:

- [`mcp_authorization`](../../../../../../plugins/filter/mcp/authorization.py)
  raises for `auth: oidc`, because a rendered config cannot carry a caller's
  token, and `mcp_authorization_is_renderable` returns `false` so the
  static-config clients drop the server instead of presenting a wrong secret.
- [`mcp_tool_server_connections`](../../../../../../plugins/filter/mcp/tool_server_connections.py)
  emits `auth_type: system_oauth` with an empty `key` for those servers, so
  Open WebUI resolves the caller's own token per request.

## See Also

- Service block vocabulary: [mcp.md](../mcp.md)
