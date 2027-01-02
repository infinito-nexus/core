# 188 - Hermes Webapp

Status: proposal of an agent, 2026-12-24.

## User Story

People write to a Hermes agent in a small box over Matrix. For long talks, files and speech they want a page in the browser.

As a person who talks to a Hermes agent, I want the Webapp of its gateway on the address of the role `web-app-hermes`, so that I can hold a long talk, send a file and speak, and nobody without a sign-in gets anywhere near the agent.

As an operator who runs the old dashboard today, I want the same switch to give me the Webapp, so that no chat and no setting is lost when upstream removes the dashboard.

## Context (2026-12-24)

Read in the image `nousresearch/hermes-agent:v1.1.0`, the version the role pins, and in the upstream pages `docker`, `desktop`, `sessions`, `features/webapp-auth`, `features/web-dashboard` and `features/api-server` of the [user guide](https://hermesagent.com/docs/user-guide/docker).

| Fact | Source |
| --- | --- |
| The gateway serves the Webapp itself, on port 9120. The image ships it prebuilt. | `gateway/webapp_listener.py`, page `docker` |
| Only `config.yaml` switches it on: `webapp.enabled`, `webapp.host`, `webapp.port`, `webapp.public_url`. A block that cannot be used leaves the Webapp off and the gateway running. | `webapp_settings` in `gateway/webapp_listener.py` |
| `dashboard.trusted_proxies` counts for the Webapp. `HERMES_DASHBOARD_PUBLIC_URL` and `dashboard.public_url` do not. | `_listener_public_url` in `gateway/run_api.py`, page `features/webapp-auth` |
| `webapp.public_url` names one address. With it set, a change from a page on any other address is refused as soon as the browser sends no `Sec-Fetch-Site`, as on a plain-http onion address, and the Keycloak button leads to the named address. Without it the Webapp takes its address from `Host` and `X-Forwarded-Proto` of a trusted proxy. | `cookie_origin_is_allowed` in `hermes_cli/dashboard_auth/request_utils.py`, `_public_host_redirect` and `_redirect_uri` in `hermes_cli/dashboard_auth/routes.py` |
| With `webapp.host: 0.0.0.0` the sign-in gate is on. The gate and its providers are mounted before the listener answers, and without a provider the Webapp does not start. | `start_gateway_api` in `gateway/run_api.py` |
| Everybody a provider admits acts as the one owner, commands on the machine included. | page `features/webapp-auth`, "One owner per Hermes" |
| The name and password provider signs its sessions with `HERMES_DASHBOARD_BASIC_AUTH_SECRET`. Without it every restart signs everybody out. | page `features/webapp-auth` |
| The session token provider registers only while `HERMES_DASHBOARD_SESSION_TOKEN` is set, and `dashboard.session_token_auth.enabled: false` turns it off. | page `features/webapp-auth` |
| A file may have 16 MiB. The microphone needs HTTPS. | page `desktop` |
| Older chats can be read, but go on only after `hermes sessions adopt`. | page `desktop` |
| `hermes backup --quick` copies `state.db` while the gateway runs and says so when it could not. | `create_quick_snapshot` in `hermes_cli/backup.py` |
| `hermes gateway migrate --backends --apply` refuses to run in a container. | page `docker` |

## Decisions

1. **The Webapp is built, for an agent inside its own box** (proposal). No line of this page names a numbered decision, so every line is a proposal of the agents that wrote it.
2. **One switch, one address** (proposal). `services.webui.enabled` gives the Webapp instead of the dashboard. `/` is the Webapp, `/v1/` and `/health` stay the API with its key. No second container, no second host name.
3. **The local ports stay** (proposal). 8501, 16512 and 16530 keep their meaning, only the port inside the container moves to 9120, the default of the Webapp.
4. **Two ways to sign in** (proposal). With Keycloak the gate in front admits the administrator and the MCP group of the role, and the Webapp behind it takes the Keycloak sign-in or the password of the role. Without Keycloak the Webapp asks for the name of the platform administrator and the generated password of the role.
5. **No Nous account** (proposal). The role renders no Nous client, and the session token provider is off.
6. **The signing secret is a generated credential of the role** (proposal), so that a restart signs nobody out.
7. **Old chats are adopted by the deploy, once** (proposal). A second deploy finds nothing to adopt and reports no change. Before the first adoption the deploy copies the chats with `hermes backup --quick` onto the same volume, because an adoption cannot be taken back.
8. **The content security policy of the platform replaces the one upstream sends** (proposal). It opens what the page needs from its own address.
9. **No fixed address in the settings** (proposal). The role leaves `webapp.public_url` out, so the Webapp answers on every address the node serves, the onion address included.

## Approach

```mermaid
flowchart LR
    P["👤 Person in the browser"] --> N["🚪 Reverse proxy"]
    N -->|"/ with Keycloak"| K["🔑 Gate: administrator and MCP group"]
    N -->|"/ without Keycloak"| W
    K --> W["💬 Webapp, port 9120, own sign-in"]
    N -->|"/v1/ and /health"| A["🤖 API, port 8642, API key"]
    subgraph C["📦 one container, one gateway"]
        W --> G["🧠 Agent"]
        A --> G
    end
    M["✉️ Matrix"] --> G
    G --> D[("💾 /opt/data")]
```

## Acceptance Criteria

### Switch

- [ ] With `services.webui.enabled: true` the root of the subdomain answers with the Webapp, and the rendered `config.yaml` holds `webapp.enabled`, `webapp.host` and `webapp.port`, and no `webapp.public_url`.
- [ ] With the switch on, the container environment holds no `HERMES_DASHBOARD`, `HERMES_DASHBOARD_PORT` and `HERMES_DASHBOARD_PUBLIC_URL`, and nothing listens on 9119.
- [ ] With the switch off, the rendered `config.yaml` holds no `webapp` section, the environment holds no sign-in variable, and nothing answers on the root but the API.
- [ ] `/v1/models` refuses a request without the API key and answers one with it, with the switch on and off.
- [ ] The local ports 8501, 16512 and 16530 are unchanged.
- [ ] The compose file and the swarm stack both render with the switch on, and publish the Webapp only where they published the dashboard.

### Doors

- [ ] Without a sign-in every page, file, WebSocket and API path of the Webapp refuses, and only the sign-in page and its own parts answer.
- [ ] The same holds from the first second after a container start: no answer of the root carries the page before a sign-in.
- [ ] A wrong password is refused.
- [ ] A forged user header (`X-Forwarded-User`, `X-Forwarded-Email`, `Remote-User` and their kin) opens nothing.
- [ ] On the clearnet and on the onion address a signed-in browser changes something from the page itself, and a change that a foreign page sends with its session is refused.
- [ ] With Keycloak, an account outside the administrator and the MCP group of the role does not get through the gate.
- [ ] `/api/status` names `basic` as the provider, `self-hosted` beside it on an HTTPS realm, and neither `nous` nor `session-token`.
- [ ] Without `HERMES_DASHBOARD_BASIC_AUTH_PASSWORD` the Webapp does not start, and the API still answers.

### Talk

- [ ] An answer of the model appears in pieces in the browser while the model still writes.
- [ ] A file of 16 MiB and a picture arrive in the talk through the proxy.
- [ ] The microphone may be asked for on the page: neither the policy of the proxy nor a header forbids it.
- [ ] A talk of ten minutes with a slow model keeps its connection.
- [ ] The sign-in page and the page after it load nothing from a foreign host.

### Accidents

- [ ] After a restart of the container the browser is still signed in, and the talk can be read again.
- [ ] A host that ran the dashboard keeps every chat and every setting after the change, and a chat from the dashboard goes on in the Webapp.
- [ ] A second deploy reports no change and adopts nothing.
- [ ] An adoption that fails stops the deploy with its message and changes no chat.
- [ ] The first deploy that finds older chats leaves one copy of them below `/opt/data/state-snapshots` before it adopts any, and stops when the copy misses them. A later deploy makes no second copy.
- [ ] A volume backed up before the change can be restored: the deploy writes nothing that the pinned version cannot read again.

### Look and size

- [ ] With the design service deployed, the sign-in page shows the corporate palette, logo and title in light and dark mode. The README names what the Webapp itself does not take over.
- [ ] The memory of the container is noted with the switch off, on, and during a talk, and fits a box of 6 GB beside the other services of the agent.
- [ ] The README of the role tells in at most ten lines how to open the page, sign in, send a file and speak.

## Findings

Read in the source of the image, not seen in a running agent. Nothing is built for either answer.

### Chats from Matrix and Telegram

| Question | Answer | Source |
| --- | --- | --- |
| Does the Webapp list them? | Yes. The list on the left has a part of its own for messaging chats. | `hermes_cli/web_routers/profiles.py`, `apps/desktop/src/app/session/hooks/use-session-list-actions.ts` |
| Can one go on there? | Yes. | `gateway/session_authority.py`, `gateway/session_controls.py` |
| Where does the answer go? | Into the room and into the page. When the room has moved on to another chat, only into the page. | `gateway/session_ingress.py`, `gateway/session_detached.py` |
| Does the room see what the person wrote in the page? | Not found out. | |

It follows that everybody who signs in reads and continues the chats of everybody who writes to the agent in a room.

### Hermes Mobile without a Nous account

The server allows it. The sign-in for apps (`/auth/native/authorize`, `/auth/native/token`) takes the password provider and the Keycloak provider, and `/api/status` names it as `native_pkce`. It sends the answer only to `127.0.0.1` or `[::1]` on the phone. The upstream pages name Hermes Mobile only beside the Nous provider. Whether the app itself offers another gateway is not found out, only the app can show it.

### Calls to foreign hosts

| Call | From | State |
| --- | --- | --- |
| Fonts of Google on the sign-in page | Browser | The proxy takes the links out. |
| Catalogue and release notes of Nous on some settings pages | Browser | The content security policy refuses them. |
| Default plugins at the start of the container (`hermes-assets.nousresearch.com`, `github.com`) | Container | Open. `security.allow_lazy_installs: false` stops it, and with it the messaging adapters that are installed on first use, Matrix among them. |
| Model list of `models.dev` when the model menu opens | Container | Open. The version has no switch for it. |

## Tests

- Unit: the rendered `config.yaml`, environment and ports for the switch on and off, with and without Keycloak, with HTTPS and with a plaintext realm.
- Browser, beside the role: every door above, a talk with the stand-in model, the file, the picture, the restart and the sign-out.
- Model: a small stand-in with the OpenAI interface that answers slowly and with fixed tool calls. No real provider and no key.
- Upgrade: deploy `main` with the dashboard on, write one chat, deploy the change, read the chat and go on with it.
