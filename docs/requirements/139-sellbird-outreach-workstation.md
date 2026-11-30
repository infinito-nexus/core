# 139 - Sellbird Outreach Agent on Workstations

## User Story

As a workstation user of an Infinito.Nexus deployment, I want the Sellbird outreach agent installed, connected to Claude Code and Codex, and bridged to the platform CRM, so that prospects, replies and meetings land in EspoCRM or SuiteCRM. My agent can read and draft, sending stays my own decision, and no CRM credential ever reaches my machine.

## Decisions (operator-confirmed 2026-11-30; do not re-litigate)

1. **Workstation role.** A new role `dsk-sellbird` installs Sellbird per user on the workstation. Rejected:
   - A hosted `web-app-sellbird`: it needs an AGPL wrapper around Sellbird's hosted mode and the Claude CLI inside a container.
   - Export-only: it drops the reply and meeting events the CRM bridge carries.
   - A docs-only recipe: it delivers nothing deployable.
2. **Pinned upstream.** Sellbird installs from `https://github.com/ethanplusai/sellbird` at commit `8c743f1c475f61f7b2c04e50501cf6938a126ed6` into a user-owned virtualenv. No fork and no patch. AGPL-3.0 code runs unmodified as a separate program.
3. **Every harness and bot.**
   - Claude Code and Codex: Sellbird's stdio MCP server via `sellbird mcp install claude` / `codex`.
   - Cursor (when `dsk-gnt-cursor` is deployed): `dsk-sellbird` merges one stdio entry `sellbird` into `~/.cursor/mcp.json` (`mcpServers.sellbird`, the same command and arguments Sellbird registers for Claude Code), touching only that key and keeping every other entry; the file is user-owned with mode `0600`.
   - Pi (when `dsk-gnt-pi` is deployed): Pi has no MCP upstream (skills and extensions only), so `dsk-sellbird` installs a Pi skill `~/.pi/agent/skills/sellbird/SKILL.md` that drives only Sellbird's read and draft CLI commands; it never names approve, send, `sending resume` or autopilot.
   - Platform bots (Open WebUI, Hermes, OpenClaw, Flowise, n8n itself, and the per-user Hermes/OpenClaw agents of `svc-ai-agent-broker` if they consume MCP servers): they cannot reach a workstation (Decision 5 stays). They get read-only MCP tools over the records the bridge wrote into the CRM, served by n8n's managed MCP Server Trigger: `sellbird_list_leads`, `sellbird_list_replies` and `sellbird_list_meetings` (records tagged `source=sellbird`, bounded page size, no write) join the `roles/web-app-n8n/meta/mcp.yml` allowlist with checked-in input schemas and are reconciled into the client roles through `sys-svc-mcp-reconcile` as today, following the ADR 0003 rules for n8n server triggers (Bearer, explicit tools, read-only, disabled until enabled).
   - Rejected: publishing the workstation's Sellbird MCP to the server, because it breaks outbound-only; Codex as Sellbird's model backend stays excluded, because Sellbird requires Codex CLI `0.159.3` exactly and refuses custom providers, while `dsk-gnt-codex` pins `0.172.0`.
4. **Model connection.** Sellbird's Claude calls follow the connection `dsk-gnt-claude` manages. With a gateway key they go through LiteLLM (`ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`); without one they use the user's own subscription login.
5. **Outbound only.**
   - The workstation opens no port; Sellbird's dashboard stays on `127.0.0.1:5555`.
   - Nothing on the server connects to the workstation.
   - The CRM API credential lives only in n8n.
6. **CRM bridge.** Sellbird's signed webhooks (`lead.created`, `reply.received`, `meeting.booked`, `stage.changed`) go to checked-in n8n workflows. Those write to EspoCRM and SuiteCRM through one restricted API user each. Odoo and ERPNext follow as separate requirements.
7. **Endpoint.**
   - The bridge endpoint is public over HTTPS.
   - Every user has their own HMAC-SHA256 secret, checked with a 5-minute replay window and delivery-ID dedup, plus a rate limit.
   - An inventory switch narrows both bridge paths to the WireGuard subnet.
   - Rejected: VPN-only, because it forces every workstation onto the platform VPN; HMAC without a VPN option, because some hosts want the narrower path.
8. **Opt-out sync in v1.** A user timer pulls the CRM's opt-out list from n8n over HTTPS with a per-user bearer. It writes only `compliance.do_not_contact` in `sellbird.local.yaml`, so an objection recorded in the CRM stops outreach (GDPR Art. 21).
9. **Safe defaults.**
   - Sending is off until the inventory opts in (`channels.email.enabled: false`).
   - Approval stays required (`require_approval: true`).
   - Precleared stays off, because it sends recipient addresses to a third party.
   - Autopilot is never set by the role.
10. **Mail.** Sellbird sends through SMTP submission of a dedicated sending mailbox on the platform's mail server. Its app password is separate from the user's SSO login.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 139"] --> P2{"✅ Operator go?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 go" --> A1
    subgraph A["🖥️ A · Workstation role dsk-sellbird"]
        A1["📦 Pinned venv + Playwright Chromium"] --> A2["⚙️ sellbird.yaml + .env 0600, safe defaults"]
        A2 --> A3["🔌 MCP into Claude Code + Codex"]
        A3 --> A4["🧠 Model via claude-gateway env or subscription"]
        A4 --> A5{"🧪 Unit + lint green?"}
        A5 -- "🔴 fix" --> A1
    end
    A5 -- "🟢" --> B1
    subgraph B["🔗 B · CRM bridge in n8n"]
        B1["🔐 Per-user HMAC secret + bearer in n8n secrets"] --> B2["🧾 Workflow: verify, dedup, rate limit"]
        B2 --> B3["🏢 EspoCRM restricted API user"]
        B2 --> B4["🏢 SuiteCRM restricted API user"]
        B3 --> B5["🚫 Opt-out pull endpoint"]
        B4 --> B5
        B5 --> B6["🛡️ Optional WireGuard allow-list"]
        B6 --> B7{"🧪 Compose deploy n8n + CRMs green?"}
        B7 -- "🔴 fix" --> B1
    end
    B7 -- "🟢" --> C1
    subgraph C["⏱️ C · Opt-out timer"]
        C1["🔄 systemd user timer"] --> C2["✍️ Rewrite only compliance.do_not_contact"]
        C2 --> C3{"🧪 Timer test green?"}
        C3 -- "🔴 fix" --> C1
    end
    C3 -- "🟢" --> F{"💬 Operator feedback + screenshots"}
    F -- "✏️ changes" --> A1
    F -- "👍 fits" --> D1["🏁 quality-high, commit with OK, draft PR on origin"]
```

## Acceptance Criteria

### Workstation role

- [ ] `roles/dsk-sellbird/` exists with `README.md`, `meta/main.yml`, `meta/services.yml`, `tasks/main.yml` and `templates/`. `make test` lint finds no role-structure violation.
- [ ] `meta/services.yml` pins `git_ref: 8c743f1c475f61f7b2c04e50501cf6938a126ed6`. The installed `pip show sellbird` resolves to that commit.
- [ ] Sellbird lives in a virtualenv owned by the workstation user (mode `0700` on its home, `SELLBIRD_HOME` set). No file of it belongs to root.
- [ ] The rendered `.env` has mode `0600` and contains no CRM credential. A unit test renders it and finds none of the EspoCRM or SuiteCRM key names.
- [ ] A fresh deploy renders `channels.email.enabled: false`, `require_approval: true` and `compliance.precleared.enabled: false`. A unit test pins all three.
- [ ] Setting `services.sellbird.sending.enabled: true` in the inventory is the only path that renders `channels.email.enabled: true`.
- [ ] The dashboard runs as a systemd user service bound to `127.0.0.1:5555`. A render test finds no other bind address.

### Harnesses

- [ ] After deploy, `~/.claude.json` has an `mcpServers.sellbird` entry whose command runs `-m sellbird mcp`.
- [ ] With `dsk-gnt-codex` deployed, `~/.codex/config.toml` has the Sellbird `[mcp_servers.*]` block, and `codex-mode gateway` followed by `codex-mode abo` keeps it.
- [ ] With `dsk-gnt-cursor` deployed, `~/.cursor/mcp.json` has an `mcpServers.sellbird` entry whose command runs `-m sellbird mcp`, every other entry of the file is preserved, and the file has mode `0600`. A unit test of the merge proves the foreign entries survive.
- [ ] With `dsk-gnt-pi` deployed, `~/.pi/agent/skills/sellbird/SKILL.md` exists, and a unit test finds none of the words approve, send, resume or autopilot in it.
- [ ] With a `dsk-gnt-claude` gateway key set, Sellbird's service environment carries `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` from `/usr/local/etc/claude-gateway.env`. Without a key it carries neither.
- [ ] `sellbird status --check` exits 0 with the `dsk-gnt-claude` pinned CLI. Otherwise the deploy fails, naming the missing isolation flag.
- [ ] The README states that the agent key reads and drafts only, and that approve, send and autopilot stay dashboard clicks.

### Platform bots

- [ ] `roles/web-app-n8n/meta/mcp.yml` lists `sellbird_list_leads`, `sellbird_list_replies` and `sellbird_list_meetings` in `tools.allowlist`, keeps `mutating_tools_enabled: false`, and a unit test pins both.
- [ ] Each of the three tools has a checked-in input schema with a bounded page size, and a unit test proves the managed MCP workflow connects exactly the allowlisted tools.
- [ ] After a deploy with Open WebUI, the n8n MCP server carrying the Sellbird tools is listed among Open WebUI's MCP servers.

### CRM bridge

- [ ] `roles/web-app-n8n/files/workflows/` holds `sellbird-espocrm.json` and `sellbird-suitecrm.json`, each carrying the ownership marker ADR 0003 requires. Both are imported only when the matching CRM role is deployed.
- [ ] A webhook POST whose `Sellbird-Signature` fails the HMAC check, or is older than 300 s, answers 401 and writes nothing to the CRM.
- [ ] A repeated `Sellbird-Delivery` id answers 2xx and creates no second record.
- [ ] More than `services.sellbird_bridge.rate_limit` events per minute from one user answer 429.
- [ ] `lead.created` creates a Lead, `reply.received` adds a Note, `meeting.booked` creates a Meeting and `stage.changed` updates the Lead status. Each record is tagged `source=sellbird` and assigned to the CRM user mapped to the signing secret.
- [ ] The EspoCRM API user's role allows create and edit on Lead, Note and Meeting only. A call to list Accounts, to export, or to delete answers 403.
- [ ] The SuiteCRM API client's role allows the same three modules only. A list call on Accounts answers 403.
- [ ] Each bridge user gets a generated HMAC secret and a bearer in `roles/web-app-n8n/meta/secrets.yml`. The README tells the operator to copy both into the workstation inventory.
- [ ] `services.sellbird_bridge.wireguard_only: true` renders an nginx `allow <wireguard subnet>; deny all;` on both bridge paths, proven by a render test for each value.

### Opt-out sync

- [ ] `GET` on the opt-out path with the user's bearer returns the CRM's opted-out addresses and domains as JSON. Without the bearer it answers 401.
- [ ] A systemd user timer runs the pull every 15 minutes and writes `compliance.do_not_contact` atomically into `sellbird.local.yaml`.
- [ ] A test feeds a `sellbird.local.yaml` that holds training keys. After the pull the training keys are unchanged and only `compliance.do_not_contact` differs.
- [ ] A failed pull leaves the previous list in place and logs the HTTP status without the bearer.

### Documentation

- [ ] `roles/dsk-sellbird/README.md` shows the data-flow diagram, the outbound-only rule, the compromise blast radius (forged leads only, no CRM read) and the secret rotation steps.
- [ ] The README states that cold B2B email to German recipients needs prior consent (UWG §7) and that sending stays off until the inventory opts in.

### Tests

- **Unit**
  - [ ] Template render tests for `.env`, `sellbird.yaml`, the systemd units and the nginx allow-list, under `tests/unit/`.
  - [ ] HMAC verify, replay window and delivery dedup, for the workflow's Code-node logic extracted into `roles/web-app-n8n/files/python/`.
  - [ ] The opt-out merge keeps every non-`do_not_contact` key.
  - [ ] The Cursor merge keeps every foreign `mcpServers` entry.
  - [ ] The Pi skill names none of approve, send, resume or autopilot.
  - [ ] The n8n MCP allowlist holds the three Sellbird tools with `mutating_tools_enabled: false`.
- **Integration**
  - [ ] A compose deploy of `web-app-n8n`, `web-app-espocrm` and `web-app-suitecrm` posts one signed event of each type. The test asserts the CRM records through the CRM API, plus one rejected unsigned post.
  - [ ] After a deploy with `web-app-openwebui`, Open WebUI's MCP server list carries the n8n server with the three Sellbird tools.
- **E2E**
  - [ ] A Playwright spec under `roles/web-app-n8n/files/playwright/` opens EspoCRM after a signed `lead.created` and finds the Lead tagged `source=sellbird`.
  - [ ] Sellbird's own dashboard stays loopback-only. n/a for Playwright against the deployment, because no server serves it.
