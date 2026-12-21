# Sellbird

## Description

[Sellbird](https://github.com/ethanplusai/sellbird) is an outreach agent that finds prospects, drafts messages and tracks replies and meetings. This role installs it per workstation user, registers its MCP server with the coding agents on the workstation and reports its events to the platform CRM through the n8n bridge of [web-app-n8n](../web-app-n8n/README.md).

## Overview

The role installs Sellbird from its upstream repository at one pinned commit into a virtualenv in `~/.local/share/sellbird`, which only the workstation user can read. It writes `.env` (mode `0600`) with the sending mailbox, the webhook secret and the opt-out bearer, and enforces the keys the deployment owns in `sellbird.yaml` and, when present, `sellbird.local.yaml`. Every other key stays the user's.

The dashboard runs as a systemd user unit on `127.0.0.1:5555`. A second user unit, started by a timer every 15 minutes, pulls the CRM's opt-out list from n8n and rewrites only `compliance.do_not_contact` in `sellbird.local.yaml`.

```mermaid
flowchart LR
    subgraph W["Workstation (outbound only)"]
        S["Sellbird + dashboard 127.0.0.1:5555"]
        T["Opt-out timer"]
        A["Claude Code, Codex, Cursor, Pi"]
    end
    subgraph P["Platform"]
        N["n8n bridge (HMAC, dedup, rate limit)"]
        C["EspoCRM / SuiteCRM restricted API user"]
        B["Open WebUI and other bots"]
    end
    A -- "stdio MCP or Pi skill" --> S
    S -- "signed webhooks" --> N
    T -- "GET opt-out list with bearer" --> N
    N -- "Lead, Note, Meeting" --> C
    N -- "read-only MCP tools" --> B
```

### Outbound only

The workstation opens no port and nothing on the platform connects to it. Sellbird posts signed events to n8n and the timer pulls the opt-out list; both are HTTPS calls from the workstation. The CRM credential lives only in n8n.

### Blast radius

A stolen webhook secret lets an attacker forge leads, notes and meetings for that one user, within the bridge's rate limit and tagged `source=sellbird`. A stolen bearer reveals the opt-out list. Neither reads, edits or deletes any other CRM record, because the CRM API user behind the bridge may only create and edit Leads, Notes and Meetings and the bridge exposes no read path beyond the opt-out list.

### Secret rotation

1. Raise `generation` of the user under `services.sellbird_bridge.users` in the n8n inventory, or rotate `sellbird_bridge_seed` to rotate every user at once.
2. Deploy `web-app-n8n`.
3. Print the new values with `python3 roles/web-app-n8n/files/python/provision/sellbird.py credentials --user <name> --generation <n>`, feeding the seed on stdin.
4. Put them into the workstation inventory as `webhook_secret` and `bridge_bearer` and deploy `dsk-sellbird`.

### Agent rights

The MCP server and the Pi skill give the agents read and draft access only. Approve, send and autopilot stay clicks in the dashboard; the role never sets autopilot.

### Consent

Cold B2B email to recipients in Germany needs their prior consent (UWG §7). Sending therefore stays off (`channels.email.enabled: false`) until the inventory sets `services.sellbird.sending.enabled: true`. Approval stays required and precleared stays off, because it sends recipient addresses to a third party.

### Licence

Sellbird itself is licensed under AGPL-3.0. The role installs and runs it unmodified as a separate program and copies none of its source. The role is under the Infinito.Nexus Community License.

## Features

- **Pinned upstream:** `services.sellbird.ref` names the audited release and `services.sellbird.commit` its commit; the deploy fails when the venv runs any other commit, so a moved tag never installs unnoticed.
- **Safe defaults:** sending off, approval required, precleared off, no autopilot.
- **Every harness:** Claude Code and Codex through `sellbird mcp install`, Cursor through a merge of `mcpServers.sellbird` into `~/.cursor/mcp.json` (mode `0600`, other entries kept), and Pi through a skill that drives only read and draft commands. Each is wired only when its `dsk-gnt-*` role is deployed.
- **Model connection:** with a `dsk-gnt-claude` gateway key the dashboard unit loads `/usr/local/etc/claude-gateway.env`; without one Sellbird uses the user's own Claude login.
- **Isolation check:** the deploy fails naming each Claude CLI isolation flag Sellbird needs that the pinned CLI lacks, then runs `sellbird status --check`.
- **Opt-out sync:** a failed pull keeps the previous list and logs only the HTTP status.
