# MCP Adapter

## Description

A reusable [Model Context Protocol](https://modelcontextprotocol.io/) adapter, instantiated once per provider application. Each instance fronts exactly one upstream, holds only that upstream's least-privileged credential, and exposes only the operations its checked-in contract names.

## Overview

Several applications have a useful read API but no MCP server, and several projects ship an MCP server that authenticates *to* the application without authenticating the client calling it. Putting either behind this adapter gives the surface a bearer of its own, an exact tool allowlist, and enforced ceilings. The deployment renders one contract per instance, so the same image serves every provider without any of them sharing a credential or a trust boundary.

## Features

- **Client-facing authentication:** The upstream credential authenticates the adapter to the provider and says nothing about who called the adapter, which is the gap the project-owned MCP sidecars leave open. Every provider renders the variables below through the shared [environment.yml.j2](templates/environment.yml.j2), and the caller's token is never forwarded upstream.
  - **OIDC by default:** While `web-app-keycloak` is deployed, every adapter provider runs with `ADAPTER_AUTH_MODE=oidc` (`MCP_ADAPTER_OIDC_PROVIDERS` in `group_vars/all/16_ai.yml`, [mcp_oidc_providers.py](../../plugins/lookup/mcp_oidc_providers.py)). A provider opts out only with the literal `mcp.adapter.oidc: false`; a quoted value or the key on a role without an adapter fails the deploy, and so does a literal `true` while `web-app-keycloak` is absent. Without Keycloak every adapter runs with `ADAPTER_AUTH_MODE=bearer`.
  - **Own audience per adapter:** In `oidc` mode the adapter accepts a Keycloak access token only for its own audience `mcp-adapter-<application_id>` (`MCP_ADAPTER_AUDIENCE_PREFIX`), verified by [oidc.py](files/python/oidc.py), issued to a client of the explicit `ADAPTER_OIDC_AZP` or `ADAPTER_OIDC_AGENTS` list, and listing the provider's `/roles/<application_id>/mcp` group (else `403`). A token for another adapter is refused with `401`, and an Open WebUI token names only the broker audience. It fails closed: the adapter refuses to start without issuer, key set URL or audience, and a token call answers `503` while no key set is known; it never falls back to `bearer`.
  - **Own bearer per consumer:** `ADAPTER_BEARER` authenticates nobody; it is only the key every consumer bearer is derived from, `HMAC-SHA256(ADAPTER_BEARER, <consumer application_id>)`. `ADAPTER_CLIENTS` lists the consumers that may present theirs: in `oidc` mode exactly the deployed clients the provider admits whose `meta/mcp.yml` declares `supported_auths` without `oidc`, in `bearer` mode every deployed admitted client, plus the CLI test client `test-e2e-cli` in `bearer` mode while `lookup('e2e_cli').runs` holds, the same predicate the destructor stage includes that role by ([mcp_adapter_clients.py](../../plugins/lookup/mcp_adapter_clients.py)). [mcp_servers.py](../../plugins/lookup/mcp_servers.py) hands each client only its own bearer, so a static-header client keeps working in `oidc` mode and a leaked bearer exposes one client only. The adapter compares the presented bearer with every admitted consumer's in constant time without an early exit, and the audit record names the consumer it resolved to, never a header. Rotating `mcp_bearer` rotates every consumer bearer of that provider at once: a client keeps the bearer it rendered at its own last deploy and answers `401` until it is redeployed, so deploy the clients in the same run as the provider. Removing a client from the inventory revokes its bearer at the next deploy.
- **Allowlist on `tools/call`:** Filtering only `tools/list` would leave every unlisted operation callable by name.
- **Read-only by default:** A non-`GET`/`HEAD` operation is refused unless `mutating_tools_enabled` is explicitly true.
- **Path arguments stay in their segment:** A value that fills a `{placeholder}` of the contracted path is percent-encoded, and an empty value or one made only of dots is refused, so a call cannot resolve to a path the contract does not name.
- **Enforced ceilings:** Request size, response size, timeout, concurrency, page size and result count come from the contract and are applied, not merely declared.
- **Bounded ranges:** A tool whose schema declares `start`, `end` and `step` has its point count checked against `result_items` and is refused with the smallest step that fits, so the upstream never scans a range whose result the adapter would discard.
- **Fail-closed on drift:** A tool contract whose hash no longer matches its pinned `schema_sha256` refuses to start.
- **Redacted audit trail:** Every call emits provider, consumer, tool, credential subject, status, duration and correlation id, and never the arguments, the response body or the credential. In `oidc` mode the consumer of a human caller is their Keycloak username, which makes the record personal data: its one purpose is to attribute each tool call and each refused tool call to the account that made it, for security audits and incident response, and its legal basis is the operator's legitimate interest in securing the service (Art. 6(1)(f) GDPR). A request refused before it is authenticated (`401`, a missing RBAC group `403`, an unreachable key set `503`) writes no record. The record goes to the container's stdout and from there through the `journald` log driver ([daemon.json.j2](../sys-svc-container/templates/daemon.json.j2)) into the host journal, so it is kept exactly as long as that journal keeps entries: `services.svc-journalctl.max_retention_sec` of [sys-svc-journalctl](../sys-svc-journalctl/README.md) plus its archive interval `max_file_sec`, bounded by its size cap. That is one week and a day by default; the deploy refuses a journal that would keep a record longer than `AI_AUDIT_RETENTION_SEC` (30 days), through [retention_cap.yml](../sys-svc-journalctl/tasks/utils/retention_cap.yml).

## Contract

The deployment renders one `ADAPTER_CONTRACT` JSON document per instance:

```json
{
  "provider": "web-app-checkmk",
  "upstream_url": "http://checkmk:5000",
  "auth_subject": "service_account",
  "mutating_tools_enabled": false,
  "tools": {
    "checkmk_list_hosts": {"method": "GET", "path": "/domain-types/host_config/collections/all"}
  },
  "limits": {
    "request_bytes": 65536,
    "response_bytes": 1048576,
    "timeout_seconds": 15,
    "concurrent_requests": 4,
    "page_size": 100,
    "result_items": 500,
    "stream_seconds": 300
  },
  "schema_sha256": "sha256:…"
}
```

`files/python/policy.py` validates it at startup. A contract missing a limit, carrying an empty allowlist, naming a wildcard path or lacking a pinned schema hash is refused before the process serves anything.

An optional `upstream_host` is sent as the `Host` header of every upstream request, for a provider that answers only its canonical domain; without it the request carries the host of `upstream_url`.

## Agent callers

In `oidc` mode the agent is the token itself: a token of a client listed in `ADAPTER_OIDC_AGENTS` names that client's one account as its `preferred_username` and carries an `owner` claim, and `X-Infinito-Agent` is ignored. The list renders empty, so no agent token reaches an adapter yet; once the agent-identity stage provisions agent clients from [agent.json.j2](../web-app-keycloak/templates/import/clients/agent.json.j2), each carries the audience of exactly the adapters it may reach (parameter `adapter_audiences`). No broker token names an adapter either. In `bearer` mode a caller that names an agent in `X-Infinito-Agent` MUST present that agent's own bearer from `ADAPTER_AGENT_TOKENS`, compared in constant time; another agent's token, a consumer bearer and `ADAPTER_BEARER` are refused with `401`. Its `tools/call` is then decided by the agent's compiled firewall policy from `ADAPTER_AGENT_POLICIES` (the `provider_mcp_policy` surface of [compile.py](../../utils/firewall/compile.py), keyed by agent code; an account `<code>0<name>` falls back to its code) on the target `<provider>/<tool>`, deny over ask over allow, an unmatched call denied. A refusal answers `403` with `firewall_refused: <verdict> by <rule>`, naming the matched rule.

## Endpoints

| Path | Method | Purpose |
|---|---|---|
| `/mcp` | POST | JSON-RPC: `initialize`, `tools/list`, `tools/call` |
| `/health` | GET | liveness, names the provider it fronts |

A tools-only server never has to stream, so every response is a plain JSON body and no SSE session state exists to get wrong.

## Upstream authentication

The adapter presents `ADAPTER_UPSTREAM_KEY` to the provider in the header named by `ADAPTER_UPSTREAM_AUTH_HEADER` (default `Authorization`), formatted by `ADAPTER_UPSTREAM_AUTH_FORMAT` (default `Bearer {key}`, where `{key}` is the credential).

| Provider style | Header | Format |
|---|---|---|
| RFC 6750 bearer | `Authorization` | `Bearer {key}` |
| Pretix | `Authorization` | `Token {key}` |
| Zammad | `Authorization` | `Token token={key}` |
| Jellyfin | `X-Emby-Token` | `{key}` |

An empty `ADAPTER_UPSTREAM_KEY` sends no header at all.

## Instance staging

The svc-stack backend [tasks/backend.yml](../svc-stack/tasks/backend.yml) stages [tasks/instance.yml](tasks/instance.yml) into `<instance>/mcp` before compose, for every consumer whose `meta/mcp.yml` declares `implementation: adapter` and whose `services.<endpoint.service_key>.enabled` holds. `adapter.upstream_credential: true` in that file also creates the empty `upstream.env` the sidecar reads a captured credential from. A role outside the svc-stack backend, such as svc-db-qdrant, still includes `tasks/instance.yml` itself.

## Secrets

The staging passes the adapter's secrets as `mcp_adapter_env` to `tasks/instance.yml`, which writes them to `adapter.env` in the instance directory with mode `0600`. The value is `lookup('mcp_adapter_env', <provider>)`: `ADAPTER_BEARER` read from the `secrets.credentials` key `mcp.credential.key` names, plus each entry of `mcp.adapter.environment` in `meta/mcp.yml`, which maps `ADAPTER_UPSTREAM_KEY` or `ADAPTER_UPSTREAM_PATH_KEY` to the credential key it is read from. A provider whose upstream needs no key declares no `environment`; the sidecar then sends no upstream credential header. The adapter service lists that file in its `env_file`, so the rendered compose file carries only non-secret keys such as `ADAPTER_CONTRACT`, `ADAPTER_CLIENTS` and `ADAPTER_PORT`.

## Image

Self-built and stdlib-only: the served surface is three JSON-RPC methods, and a dependency-free image has no transitive supply chain to audit per release. The container runs as a non-root user with a read-only root filesystem and all Linux capabilities dropped.

## Further resources

- [Model Context Protocol](https://modelcontextprotocol.io/)
- [MCP service block](../../docs/contributing/design/role/services/mcp.md)
- [MCP user delegation audit](../../docs/contributing/design/role/services/mcp/delegation.md)
