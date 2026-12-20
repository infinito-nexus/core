# MCP Adapter

## Description

A reusable [Model Context Protocol](https://modelcontextprotocol.io/) adapter, instantiated once per provider application. Each instance fronts exactly one upstream, holds only that upstream's least-privileged credential, and exposes only the operations its checked-in contract names.

## Overview

Several applications have a useful read API but no MCP server, and several projects ship an MCP server that authenticates *to* the application without authenticating the client calling it. Putting either behind this adapter gives the surface a bearer of its own, an exact tool allowlist, and enforced ceilings. The deployment renders one contract per instance, so the same image serves every provider without any of them sharing a credential or a trust boundary.

## Features

- **Client-facing authentication:** Every client presents a bearer of its own, derived from the adapter's key (see [Client callers](#client-callers)). The upstream credential authenticates the adapter to the provider and says nothing about who called the adapter, which is the gap the project-owned MCP sidecars leave open.
- **Allowlist on `tools/call`:** Filtering only `tools/list` would leave every unlisted operation callable by name.
- **Read-only by default:** A non-`GET`/`HEAD` operation is refused unless `mutating_tools_enabled` is explicitly true.
- **Path arguments stay in their segment:** A value that fills a `{placeholder}` of the contracted path is percent-encoded, and an empty value or one made only of dots is refused, so a call cannot resolve to a path the contract does not name.
- **Enforced ceilings:** Request size, response size, timeout, concurrency, page size and result count come from the contract and are applied, not merely declared.
- **Bounded ranges:** A tool whose schema declares `start`, `end` and `step` has its point count checked against `result_items` and is refused with the smallest step that fits, so the upstream never scans a range whose result the adapter would discard.
- **Fail-closed on drift:** A tool contract whose hash no longer matches its pinned `schema_sha256` refuses to start.
- **Redacted audit trail:** Every call emits provider, consumer, tool, credential subject, status, duration and correlation id, and never the arguments, the response body or the credential. The consumer is the identity the bearer proves: the agent name on the agent path, the client's application id on the client path. No request header names it.

## Client callers

A caller without `X-Infinito-Agent` MUST present the bearer derived for its own application id: `HMAC-SHA256(key = ADAPTER_BEARER, message = <application id>)`, hex-encoded. `ADAPTER_CLIENTS` is the JSON list of the application ids this instance admits; the adapter recomputes each one's bearer and compares the presented token with all of them through `hmac.compare_digest`, without stopping at a match, so the response time does not reveal which client a token belongs to. The match names the consumer in the audit record.

- **Controller side:** `lookup('mcp_client_bearer', <provider>, <consumer>)` and `lookup('mcp_servers')` hand each client the bearer derived for it, through the same `consumer_bearer` in [auth.py](files/python/auth.py) the adapter runs. No per-consumer secret is stored in the inventory.
- **Admission:** Every provider compose renders `ADAPTER_CLIENTS` through the `adapter_clients` macro of [clients.yml.j2](templates/clients.yml.j2), backed by `lookup('mcp_adapter_clients', <provider>)`: the clients `mcp_servers` admits for the provider, plus the `test-e2e-cli` probe while `lookup('e2e_cli').runs` holds, the same predicate the destructor stage includes that role by.
- **Refusal:** `ADAPTER_BEARER` is the derivation key and never a client credential. The base bearer, a bearer derived for an id outside `ADAPTER_CLIENTS`, and any bearer while `ADAPTER_CLIENTS` is empty answer `401`, as does a derived bearer sent with `X-Infinito-Agent`.
- **Rotation:** Rotating `ADAPTER_BEARER` rotates every client's bearer at once. A client keeps the bearer it rendered at its own last deploy and answers `401` until it is redeployed, so deploy the clients in the same run as the provider. A single client is revoked by dropping it from `ADAPTER_CLIENTS`, which the next deploy renders; rotating one client alone would need a stored secret per provider and client pair.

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

A caller that names an agent in `X-Infinito-Agent` MUST present that agent's own bearer from `ADAPTER_AGENT_TOKENS`, compared in constant time; another agent's token, a client's derived bearer and `ADAPTER_BEARER` are refused with `401`. Its `tools/call` is then decided by the agent's compiled firewall policy from `ADAPTER_AGENT_POLICIES` (the `mcp_policy` surface of [compile.py](../../utils/firewall/compile.py)) on the target `<provider>/<tool>`, deny over ask over allow, an unmatched call denied. A refusal answers `403` with `firewall_refused: <verdict> by <rule>`, naming the matched rule.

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
