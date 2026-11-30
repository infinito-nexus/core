# 140 - MiroFish Prediction Engine

## User Story

As a platform user, I want MiroFish deployed behind single sign-on, with its model calls on the platform gateway and its simulations readable through MCP, so that I can rehearse scenarios from my own documents. Claude Code, Codex and the platform agents can then read results without anyone reaching an unauthenticated backend.

## Decisions (operator-confirmed 2026-11-30; do not re-litigate)

1. **Upstream with Zep Cloud, opt-in.** A new role `web-app-mirofish` deploys `https://github.com/666ghj/MiroFish` at commit `7657031ac01184afe2cb220f5ee3545573b5e843`. Its knowledge graph uses Zep Cloud, because upstream refuses `ZEP_API_URL`. The role deploys only when the inventory sets `credentials.zep_api_key`. Rejected:
   - A self-hosted graph via the Neo4j fork: stale since 2026-03 and a new Neo4j role.
   - A requirement without a role: it delivers nothing.
2. **Own production image.** The role builds its own image from the pinned commit: frontend `vite build` served as static files, backend under gunicorn with `FLASK_DEBUG=false`. Rejected: upstream `ghcr.io/666ghj/mirofish:latest`, which is unpinned and runs `npm run dev`.
3. **Model gateway.** `LLM_BASE_URL` points at LiteLLM with a per-consumer virtual key. `LLM_MODEL_NAME` names a gateway alias. `OASIS_DEFAULT_MAX_ROUNDS` defaults to 10 to cap cost.
4. **Single sign-on.** Upstream has no authentication and sends CORS `*`. An OAuth2 proxy with Keycloak admits only the `administrator` and `mirofish-user` groups, and the backend port is never published.
5. **MCP through the adapter.** One `svc-ai-mcp-adapter` instance, `openapi_allowlist`, read-only. Tools:
   - `mirofish_list_simulations`, `mirofish_get_simulation`, `mirofish_get_run_status`, `mirofish_get_timeline`
   - `mirofish_list_reports`, `mirofish_get_report`

   Start, stop, interview and chat stay out of the allowlist because they spend model tokens.
6. **Every harness and bot.**
   - Platform bots (Open WebUI, Hermes, OpenClaw, Flowise) get the adapter through `sys-svc-mcp-reconcile` with `exposure: internal`. n8n's MCP client speaks SSE only, so it is not a reconciled client of a `streamable_http` adapter.
   - Workstation harnesses (Claude Code, Codex, Cursor, Pi) get it through a new role `dsk-mcp-remote`. Its list `services.mcp-remote.servers` (`name`, `url`, `bearer`) renders into each installed harness. Bearer files are `0600`, and no task logs the bearer. This needs `exposure: public` on the adapter.
   - Rejected: one workstation role per application. Every further adapter would need its own role for the same four targets.
7. **Data egress is documented.** The README states that uploaded documents and extracted entities go to Zep Cloud and to whatever model the gateway routes to.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 140"] --> P2{"✅ Operator go?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 go" --> A1
    subgraph A["🐟 A · Role web-app-mirofish"]
        A1["🏗️ Pinned image: vite build + gunicorn"] --> A2["🔑 Secrets: SECRET_KEY, Zep key opt-in gate"]
        A2 --> A3["🧠 LiteLLM virtual key + alias"]
        A3 --> A4["🛡️ oauth2-proxy + Keycloak groups"]
        A4 --> A5{"🧪 Compose + swarm deploy green?"}
        A5 -- "🔴 fix" --> A1
    end
    A5 -- "🟢" --> AF{"💬 Operator feedback + screenshots"}
    AF -- "✏️ changes" --> A1
    AF -- "👍" --> B1
    subgraph B["🔌 B · MCP adapter"]
        B1["📜 tools.json + meta/mcp.yml, sha256 pinned"] --> B2["🔁 mcp-reconcile into platform clients"]
        B2 --> B3{"🧪 tools/list + read probe green?"}
        B3 -- "🔴 fix" --> B1
    end
    B3 -- "🟢" --> D1["🏁 quality-high, commit with OK, draft PR on origin"]
```

## Acceptance Criteria

### Role

- [ ] `roles/web-app-mirofish/` exists with `README.md`, `meta/` (`info.yml`, `license.yml`, `services.yml`, `secrets.yml`, `domains.yml`, `networks.yml`, `rbac.yml`, `variants.yml`, `volumes.yml`, `mcp.yml`), `tasks/` and `templates/`. The `make test` lints pass.
- [ ] The image build checks out commit `7657031ac01184afe2cb220f5ee3545573b5e843`. The container's start command contains neither `npm run dev` nor `vite`.
- [ ] Without `credentials.zep_api_key` the role stops with a message that names the key and the data egress, and starts nothing.
- [ ] `SECRET_KEY` is a generated credential. A render test finds the literal `mirofish-secret-key` nowhere.
- [ ] `LLM_BASE_URL` renders to the LiteLLM service URL, and `LLM_API_KEY` to this application's virtual key. `LLM_MODEL_NAME` is a gateway alias.
- [ ] `/app/backend/uploads` is a named volume that the volume backup captures.
- [ ] Port 5001 is published in neither compose nor swarm. A render test of both modes finds it under no `ports` key.

### Access

- [ ] An unauthenticated request to the canonical domain redirects to Keycloak.
- [ ] A Keycloak user outside `administrator` and `mirofish-user` gets 403.
- [ ] A user in `mirofish-user` reaches the UI, and `/api/simulation/list` answers 200 through the proxy.

### MCP

- [ ] `roles/web-app-mirofish/meta/mcp.yml` declares `classification: adapter_server`, `adapter.type: openapi_allowlist`, `exposure: internal`, `mutating_tools_enabled: false` and an allowlist of exactly the six tools in Decision 5.
- [ ] `roles/web-app-mirofish/files/mcp/tools.json` maps each tool to a `GET` path. Its `schema_sha256` matches, and the adapter refuses to start after a one-byte edit.
- [ ] `tools/call` on `mirofish_start` (not allowlisted) answers an error, and the backend log shows no request.
- [ ] After a deploy with Open WebUI, `sys-svc-mcp-reconcile` lists the MiroFish adapter in Open WebUI's MCP servers.
- [ ] With `exposure: public`, a call from outside the deployment without the bearer answers 401.

### Harnesses

- [ ] `roles/dsk-mcp-remote/` exists, and the `make test` lints pass.
- [ ] One `services.mcp-remote.servers` entry renders into Claude Code, Codex, Cursor and Pi. Foreign Cursor and Codex TOML entries survive, and the bearer is not inline in the Codex TOML.
- [ ] The Pi helper script calls a tool against a fake JSON-RPC response and prints its result.
- [ ] The platform bots Open WebUI, Hermes, OpenClaw and Flowise are reconciled clients of the adapter.

### Documentation

- [ ] The README documents the Zep Cloud egress, the cost cap, the SSO groups, the six MCP tools, and the `dsk-mcp-remote` inventory example for the workstation harnesses.

### Tests

- **Unit**
  - [ ] Render tests for the env file, the Zep opt-in gate, the published ports in both modes, and the `mcp.yml` contract hash.
  - [ ] `dsk-mcp-remote` tests render the four targets from one entry, keep foreign Cursor and TOML entries, and keep the bearer out of the TOML.
  - [ ] A unit test runs the Pi helper against a fake JSON-RPC response.
- **Integration**
  - [ ] A compose deploy with a dummy Zep key starts the backend. `/health` answers 200 and the adapter's read probe `mirofish_list_simulations` returns an empty list.
  - [ ] After a deploy with Open WebUI, the reconcile lists the MiroFish adapter among Open WebUI's MCP servers.
- **E2E**
  - [ ] A Playwright spec under `roles/web-app-mirofish/files/playwright/` signs in as a `mirofish-user` and sees the home view.
  - [ ] Biber, outside both groups, gets 403.
  - [ ] Building a graph needs live Zep Cloud and is n/a in CI.
