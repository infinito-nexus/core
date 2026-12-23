# MiroFish

## Description

[MiroFish](https://github.com/666ghj/MiroFish) is a swarm intelligence engine. It extracts entities and relations from uploaded documents into a knowledge graph, seeds a population of agents from it and lets them interact on simulated social platforms, so a scenario can be rehearsed round by round and summarised in a report. MiroFish is licensed under the AGPL-3.0.

## Overview

This role builds MiroFish from the pinned upstream commit (`ref` in [`meta/services.yml`](./meta/services.yml)) and serves it behind the platform proxy. The role itself is part of Infinito.Nexus and licensed under the Infinito.Nexus Community License; it ships no MiroFish source. Its [`files/Dockerfile`](./files/Dockerfile) checks out that commit at build time, verifies the checked-out head and builds an unmodified upstream tree into two images:

- **mirofish:** nginx serving the frontend that `vite build` produced, forwarding `/api/` and `/health` to the backend. It is the only service with a published port.
- **backend:** the upstream Flask application under gunicorn with `FLASK_DEBUG=false`. Before gunicorn starts, the container runs the upstream `Config.validate()`, so a missing model or Zep key stops it the way the upstream launcher would. The backend port is never published, neither in compose nor in swarm, and the backend joins only the role's own network.
- **mirofishmcp:** the read-only MCP adapter, see below.

The upstream image `ghcr.io/666ghj/mirofish:latest` is not used: it is unpinned and runs the Vite development server.

### Zep Cloud egress

MiroFish builds its knowledge graph in Zep Cloud only; upstream refuses a self-hosted `ZEP_API_URL`. Every document a user uploads and every entity and relation extracted from it leaves this deployment for Zep Cloud, and every prompt, document chunk and agent action goes to whatever model the gateway routes the alias to. The role therefore deploys only on an explicit opt-in: without `credentials.zep_api_key` the guard stops the role before anything starts, naming the key and this egress.

```yaml
applications:
  web-app-mirofish:
    secrets:
      credentials:
        zep_api_key: "<the key of your own Zep Cloud account>"
```

### Model gateway and cost cap

`LLM_BASE_URL` points at the shared LiteLLM gateway inside the deployment, `LLM_API_KEY` is this role's own virtual key and `LLM_MODEL_NAME` is the gateway's chat alias, so MiroFish never holds a provider key and its spend is attributed to it. Simulations call the model for every agent in every round, so `OASIS_DEFAULT_MAX_ROUNDS` is capped at `services.backend.max_rounds`, 10 by default. The role refuses to start without a usable gateway, because the backend does.

### Single sign-on

MiroFish has no authentication and answers every origin. An OAuth2 proxy in front of Keycloak guards the whole domain, `/api/` included, and admits only the `administrator` and `mirofish-user` groups of this application; every other Keycloak user gets 403 after signing in. Grant access with:

```yaml
users:
  alice:
    application_roles:
      web-app-mirofish: [mirofish-user]
```

The role refuses to deploy without Keycloak in the inventory, because MiroFish would otherwise be public.

### State and backup

Uploaded documents, simulation runs and reports live in the `uploads` volume at `/app/backend/uploads`, which the volume backup captures. The backend runs one worker, because the simulation runner keeps its running processes in memory.

A simulation on the Twitter-like platform loads the recommendation model `Twitter/twhin-bert-base` from Hugging Face on first use. It stays in the container, so a recreated container loads it again.

### MCP

One instance of [svc-ai-mcp-adapter](../svc-ai-mcp-adapter/README.md) fronts the backend with an exact, read-only allowlist pinned by [`files/mcp/tools.json`](./files/mcp/tools.json):

| Tool | Upstream route |
|---|---|
| `mirofish_list_simulations` | `GET /api/simulation/list` |
| `mirofish_get_simulation` | `GET /api/simulation/{simulation_id}` |
| `mirofish_get_run_status` | `GET /api/simulation/{simulation_id}/run-status` |
| `mirofish_get_timeline` | `GET /api/simulation/{simulation_id}/timeline` |
| `mirofish_list_reports` | `GET /api/report/list` |
| `mirofish_get_report` | `GET /api/report/{report_id}` |

Starting, stopping, interviewing and chatting stay out, because each of them spends model tokens. The adapter refuses any other tool by name, refuses to start when the contract no longer matches its pinned `schema_sha256`, and answers every caller without the adapter's own bearer with 401.

With the default `exposure: internal`, Open WebUI, Hermes, OpenClaw and Flowise on the same deployment receive the adapter through `sys-svc-mcp-reconcile`. n8n is not among them: its MCP client speaks SSE only, and the adapter serves streamable HTTP.

### Coding agents on a workstation

Claude Code, Codex, Cursor and Pi reach the adapter only when the inventory publishes it on the MiroFish domain, where it bypasses the SSO gate and is guarded by its own bearer and the declared rate limits:

```yaml
applications:
  web-app-mirofish:
    mcp:
      exposure: public
```

The workstation then lists the server once for [dsk-mcp-remote](../dsk-mcp-remote/README.md), which registers it in every agent it finds: `claude mcp add --transport http` for Claude Code, a `[mcp_servers.mirofish]` table with the bearer in an environment variable for Codex, `mcpServers.mirofish` for Cursor and a skill for Pi.

```yaml
applications:
  dsk-mcp-remote:
    services:
      mcp-remote:
        servers:
          - name: mirofish
            url: https://mirofish.ai.example.org/mcp
            bearer: "<credentials.mcp_bearer of web-app-mirofish>"
```

> [!WARNING]
> Public exposure hands every workstation the adapter's base bearer, the same one every internal client (Open WebUI, Hermes, OpenClaw, Flowise) holds. The adapter therefore audits workstation calls as `unknown`, and revoking a single workstation means rotating the bearer for every client. TODO: [requirement 136](../../docs/requirements/136-mcp-adapter-per-consumer-bearers.md) replaces it with derived per-consumer bearers.

## Features

- **Pinned production build:** frontend bundle and gunicorn backend from one verified upstream commit, without the development servers.
- **Explicit data egress opt-in:** no deployment without the operator's own Zep Cloud key.
- **Model calls on the platform gateway:** a per-consumer virtual key and a capped round count.
- **Group-gated access:** only `administrator` and `mirofish-user` pass the gate.
- **Read-only MCP surface:** six allowlisted tools for platform agents and, on request, workstation coding agents.
- **Generated Flask secret:** `SECRET_KEY` comes from the credential store instead of the shared upstream fallback.

## Further Resources

- [MiroFish on GitHub](https://github.com/666ghj/MiroFish)
- [Zep Cloud](https://www.getzep.com/)
- [OASIS social simulation](https://github.com/camel-ai/oasis)
