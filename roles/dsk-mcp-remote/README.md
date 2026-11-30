# Remote MCP Servers

## Description

The [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) lets a coding agent call the tools of a server. A remote MCP server speaks it over streamable HTTP and admits a client by a bearer token.

## Overview

This role owns one inventory list, `services.mcp-remote.servers`, as the single source of the remote MCP servers a workstation uses. Every entry carries a `name`, the server's `url` and its `bearer`. The role renders each entry into every coding agent the same host deploys and leaves the agents it does not find alone:

| Agent | Where the server lands | Where the bearer lands |
|---|---|---|
| [Claude Code](../dsk-gnt-claude/README.md) | `claude mcp add --transport http --scope user` | an `Authorization` header in Claude's own user configuration |
| [Codex](../dsk-gnt-codex/README.md) | `[mcp_servers.<name>]` in `~/.codex/config.toml`, written by `codex mcp add --url` | `~/.codex/.env`, named by `bearer_token_env_var` |
| [Cursor](../dsk-gnt-cursor/README.md) | `mcpServers.<name>` in `~/.cursor/mcp.json` | an `Authorization` header in the same file |
| [Pi](../dsk-gnt-pi/README.md) | the skill `~/.pi/agent/skills/mcp-<name>/SKILL.md` | `~/.config/infinito/mcp-remote/<name>.json`, read by `infinito-mcp-call` |

Pi has no MCP client of its own. Each server therefore becomes one Pi skill that runs `/usr/local/bin/infinito-mcp-call`, a small standard-library client that sends `initialize`, `tools/list` and `tools/call` over streamable HTTP and accepts plain JSON as well as event-stream answers.

The role records the names it rendered in `~/.config/infinito/mcp-remote.json`. A server removed from the list is removed from every agent again; servers the user added by hand stay untouched.

A server is only usable from a workstation when the workstation can reach it. A server deployed behind the platform's MCP adapter, such as MiroFish, needs `exposure: public` on that adapter.

> [!WARNING]
> For an adapter, the `bearer` listed here is the provider's base bearer, the same one every internal client (Open WebUI, Hermes, OpenClaw, Flowise) holds. The adapter therefore audits workstation calls as `unknown`, and revoking a single workstation means rotating the bearer for every client. TODO: [requirement 136](../../docs/requirements/136-mcp-adapter-per-consumer-bearers.md) replaces it with derived per-consumer bearers.

## Features

- **One list, every agent:** each entry reaches Claude Code, Codex, Cursor and Pi without a role per server.
- **Bearer kept out of logs:** the renderer gets the list on standard input under `no_log`, and the Codex and Pi configurations name the bearer by variable or file instead of carrying it.
- **User-owned and private:** every file the role writes belongs to the workstation user with mode `0600`, every directory it creates `0700`.
- **Foreign entries preserved:** only the servers the role rendered are added, updated or removed.
- **Survives the Codex mode switch:** `codex-mode gateway` and `codex-mode abo` keep the `mcp_servers` tables of `~/.codex/config.toml`.
- **Idempotent:** an agent is touched only when its entry differs from the list.

## Configuration

```yaml
applications:
  dsk-mcp-remote:
    services:
      mcp-remote:
        servers:
          - name: mirofish
            url: https://<mirofish adapter public URL>/mcp
            bearer: "<the adapter's mcp_bearer>"
```

A `name` consists of lowercase letters and digits joined by single hyphens, because it also names the Pi skill and the Codex bearer variable `INFINITO_MCP_<NAME>_BEARER`.

Codex reads `~/.codex/.env` when it starts, so a Codex session that is already running keeps the old bearer until it is restarted.

## Developer Notes

Per-application workstation roles, one per MCP server, were rejected: each would repeat the logic for all four agents, and a fifth agent would have to be taught to every one of them.
