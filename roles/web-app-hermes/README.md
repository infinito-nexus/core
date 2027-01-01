# Hermes Agent

## Description

[Hermes Agent](https://hermes-agent.nousresearch.com/) is an agent runtime from Nous Research that runs tool-using agent sessions against OpenAI-compatible model backends. In gateway mode it serves an OpenAI-compatible HTTP API, where clients address the agent with the same request shape they use for a plain model. The gateway also serves a Webapp, a page in the browser for long talks, files and speech.

## Overview

This role deploys Hermes Agent in gateway mode as a Docker service, published behind the reverse proxy on its own subdomain, with its compose service pinned to the isolating runtime that the Kata & gVisor role selects for the host. The OpenAI-compatible API answers on the subdomain. The Webapp is optional and off by default; switched on, it takes the subdomain root and the API stays under `/v1/` and `/health`. The API server is protected by a generated bearer key, and when the LiteLLM Gateway is part of the deployment the agent's model endpoint is pointed at that gateway with a per-consumer virtual key. Agent state lives in a named volume that the Backup Docker Volumes service captures when it is enabled.

## Features

- **OpenAI-compatible gateway:** The container starts the agent with the `gateway` command and answers OpenAI-style `/v1` requests on its own subdomain.
- **Bearer-key API server:** The API server is gated by a generated `API_SERVER_KEY`, and calls to `/v1/models` without that key are rejected.
- **Optional Webapp:** With `services.webui.enabled` set, the gateway serves the Webapp from the agent container on the subdomain root. It is off by default. See [Webapp](#webapp).
- **Webapp sign-in:** The Webapp carries a password form backed by a generated credential of this role, and does not start without a sign-in provider. With Keycloak deployed, the OAuth2 proxy admits the administrator and MCP groups in front of it, and an HTTPS realm adds an OIDC button beside the form.
- **Corporate design:** With the design service deployed, the sign-in page renders the corporate palette, logo and title in light and dark mode, and the Webapp takes the palette and the font.
- **Isolating runtime:** The compose service is pinned to Kata Containers when hardware virtualization and the Kata shim are present, and to gVisor otherwise.
- **Gateway-routed models:** With the LiteLLM Gateway deployed, the agent's model base URL points at that gateway and authenticates with a per-consumer virtual key. `config.yaml` then pins `model.provider: ollama-cloud` and `model.default` to the gateway alias in `services.hermes.model`, or to the platform chat model when that is empty, so the chat works without `/model`.
- **MCP client contract:** With Home Assistant deployed, the role declares the MCP client side of the platform contract as an internal streamable-HTTP client with a read-only tool policy. Every discovered server is rendered into `config.yaml` under `mcp_servers` in the agent's `HERMES_HOME`, with the bearer referenced as `${env:<ROLE>_MCP_TOKEN}` so the config file carries no secret. The end-to-end check of the role runs `hermes mcp test` per server and fails when one does not answer.
- **Persistent agent data:** Agent state is stored in a named volume mounted at `/opt/data`, which the Backup Docker Volumes service captures without stopping the container.
- **Health endpoint:** A `/health` endpoint reports the runtime status and backs the container healthcheck.

## Logs

Read them with `docker logs hermes`. They hold the access log, the errors and one line for each request with a wrong API key. Neither the key nor a query string is printed. The address in an access line is the one of the reverse proxy, whose own access line names the visitor. The access log comes from a small plugin of this role, [access_log.py](./files/python/access_log.py), because the image has no setting for it.

The Webapp has no access log of its own. The refused sign-ins at its password form are only in `/opt/data/logs/dashboard-auth.log`, because the image fixes that path.

Hermes also keeps files of limited size below `/opt/data/logs`. `agent.log`, `errors.log` and `gateway.log` repeat its messages, and `gateways/default` repeats the access lines. The image has no switch for them.

## Further Resources

- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/PUxq9QvoaTxiHSvdkRsR71)

## Webapp

### How to use it

1. Open the address of the agent in the browser.
2. With Keycloak, sign in there first.
3. Enter the name of the platform administrator and the password of the Webapp and press "Sign in", or press the button of the identity provider. The operator hands out the password.
4. On the first visit a welcome covers the page. Press Escape to close it.
5. Write into the field at the bottom and press Enter. The answer appears while the agent writes it.
6. To send a file or a picture, press the plus sign beside the field, choose "Files and photos" and pick it. Files of up to 16 MiB arrive.
7. To speak, press "Dictate" beside the field and allow the browser to use the microphone. Your words appear in the field, press Enter to send them. This works only on an address that starts with `https`.
8. Older talks stand in the list on the left. Press one to read it and to go on.
9. To leave, open the settings, then "Gateways", and press "Sign out".

### Switch

The Webapp is controlled by `services.webui.enabled` and is off by default. Set it in the inventory and redeploy:

```yaml
applications:
  web-app-hermes:
    services:
      webui:
        enabled: true
```

| Switch | Subdomain root | Published container ports | Webapp settings, sign-in and design carriers |
| --- | --- | --- | --- |
| Off | API server, like every other path | `8642` | None |
| On | Webapp | `8642` and `9120` | Rendered |

With the switch on, the reverse proxy splits the subdomain by path:

| Path | Target | Protection |
| --- | --- | --- |
| `/` | Webapp on container port `9120` | Webapp sign-in, behind the OAuth2 proxy when Keycloak is deployed |
| `/v1/`, `/health` | API server on container port `8642` | `API_SERVER_KEY` |

The deploy runs `hermes sessions adopt` once the Webapp serves, so that talks begun elsewhere go on in it. A deploy that finds nothing to adopt reports no change, and a talk that cannot go on is named in the output.
An adopted talk stays with the gateway: Hermes offers no way back except a copy from before. The deploy therefore makes one copy before the first adoption, `/opt/data/state-snapshots/<time>-before-adoption`, and stops when the copy misses the talks. To put it back, enter `/backup snapshot restore <time>-before-adoption` in the terminal of Hermes (`hermes --cli`) inside the container, and again until Hermes answers that the copy is restored. Everything written since is lost then, and the next deploy adopts the talks again unless `services.webui.enabled` is off.

### Sign-in

`HERMES_DASHBOARD_BASIC_AUTH_USERNAME` carries the administrator username, `HERMES_DASHBOARD_BASIC_AUTH_PASSWORD` the generated credential `secrets.credentials.webui_password` of this role, and `HERMES_DASHBOARD_BASIC_AUTH_SECRET` the generated key `secrets.credentials.webui_session_secret` that signs the sessions, so that a restart signs nobody out.

| Deployment | In front of the Webapp | Webapp sign-in page |
| --- | --- | --- |
| Keycloak deployed, HTTPS realm | OAuth2 proxy, administrator and MCP groups only | Password form plus the OIDC button (`HERMES_DASHBOARD_OIDC_*`), which signs in through the role's own confidential client `hermes-web` |
| Keycloak deployed, plaintext `.onion` realm | OAuth2 proxy, administrator and MCP groups only | Password form; the OIDC provider of the Webapp takes an HTTPS issuer only, so the role renders no OIDC variables |
| Keycloak absent | Nothing | Password form |

Read the password from the inventory at `applications.web-app-hermes.secrets.credentials.webui_password`. The platform administrator password is not part of the agent container environment.
An inventory that lacks one of the two credentials gets it from `infinito administration inventory provision`, which leaves the existing ones alone.

Everybody who signs in acts as the one owner of the agent. They read and continue every talk of it, the ones from Matrix and Telegram included, and use its tools.

Before you switch the Webapp on for an agent that sits in rooms with other people:

- Give the password and the administrator and MCP groups only to people who may read those rooms.
- Tell the members of the rooms who reads there, and name the Webapp in your privacy notice.
- Delete the copy below `/opt/data/state-snapshots` once the talks go on in the Webapp, because it holds the messages of the rooms too.

The Webapp accepts a change only from a page of its own address. The role sets no fixed public URL: the Webapp reads its address from the request the proxy hands on, so the sign-in and every change work on the clearnet and on the onion address of a node.

### Configuration

`/opt/data/config.yaml` is rendered by the deploy, mounted at `/opt/seed/config.yaml` and copied onto the data volume by `/etc/cont-init.d/02-reconcile-matrix-env` before the gateway starts, so the gateway and the Webapp can write it. The copy runs on every start, so a setting changed in the Webapp lasts until the next start of the container. Change the inventory to persist one.

`server.matrix.e2ee_mode` sets the Matrix encryption: `auto` (the default), `"off"`, `optional` or `required`. Write `"off"` in quotes, because YAML reads the bare word as false and the deploy then stops. `server.matrix.free_response_rooms` lists the ids of the rooms in which Hermes answers without being mentioned.

The same hook then reconciles the role's Matrix settings in `/opt/data/.env`, which the gateway loads over the container environment. It runs after the image's `01-hermes-setup`, which creates that file on the first start, so the first start already gets the role's `MATRIX_E2EE_MODE`. Lines it writes end in `# role-managed` and are removed again once the role stops setting them. In `auto` mode a hand-set `MATRIX_E2EE_MODE` line wins; an explicit role mode replaces it.

`services.hermes.bot_desktop.location` (`auto`, `terminal` or `gateway`) becomes `bot_desktop.placement` in `config.yaml`; the inventory key avoids the name `placement`, which `meta/services.yml` reserves for swarm node pinning. `auto`, the default, lets Hermes follow its terminal backend; when that backend is a remote host without a desktop stack (Xvnc, Xfce), the browser and computer-use desktop fail there. `gateway` keeps the desktop in the agent container whatever the terminal backend. Any other value fails the deploy naming the three.

`services.hermes.speech` sets how voice messages are transcribed. `language` becomes `stt.language`: empty, the default, lets the speech model detect the language of each message, and a code such as `de` forces one. Without the key Hermes assumes English and turns speech in any other language into broken English. `model` becomes `stt.local.model`, the size of the local Whisper model.

`services.hermes.compression.threshold_tokens` becomes `compression.threshold_tokens` in `config.yaml`: a chat is compacted at that many tokens or at Hermes' own share of the model window, whichever comes first. Without the cap a model with a window of 1000000 tokens compacts only at 500000, and every call until then sends the whole chat. A lower value compacts more often, and each compaction can lose detail. `0` removes the cap. Subagents follow the same cap while `delegation.compression_threshold_tokens` is unset.

### Corporate design

| Carrier | Content |
| --- | --- |
| Role stylesheet | The palette, logo and font of the sign-in page, and the window, accent, danger and font variables of the Webapp. |
| Design script | Sets the title and the favicon and mirrors the light or dark mode chosen in the Webapp into `data-design-theme`. |

The Webapp keeps the following of its own:

- The Hermes logo and the artwork inside the page.
- The title of the browser tab once a talk is open.
- The colors of a skin or an accent a person chose in the settings.

### Content security policy

The sign-in page and the page after it load nothing from a foreign host. A page the agent wrote and shows as a preview runs in a sandbox and gets no foreign library either.

## Allowed networks

`server.allowed_networks` limits the whole address of the agent to the listed source networks: the Webapp, `/v1/`, `/health`, the previews and the endpoints of the OAuth2 proxy. Each entry is an IPv4 or IPv6 address or a CIDR block, and a malformed one stops the deploy. Every other client gets `403` before the reverse proxy picks a target. The list ships empty, and an empty list leaves the address open to everybody.

To open the agent only inside a WireGuard mesh, list the `subnet` of that mesh from `networks.meshes` of [svc-net-wireguard](../svc-net-wireguard/README.md):

```yaml
applications:
  web-app-hermes:
    server:
      allowed_networks:
        - 10.100.0.0/24
```

A device in the mesh must also reach the server through the tunnel. Let the name of the agent resolve to the mesh address of the server there, in the DNS of the mesh or in the hosts file of the device. With the public address the request leaves outside the tunnel, arrives from the public address of the device and gets `403`.

Who belongs in the list, and who does not:

| Client | What to do |
| --- | --- |
| Programs that call `/v1/` through the public name, containers on the same host included | List their source address. |
| Deploy probe, web health check and CSP check | Nothing. With a list set, the role declares `403` as an expected answer. They then prove that the reverse proxy answers, not that Hermes runs behind it. The healthcheck inside the container still does. |
| Blackbox probe of Prometheus | Nothing. It counts `403` as up, so it no longer notices a stopped Hermes. |
| Certificate renewal | Nothing. The challenge is answered by a server block of its own on port 80. |
| Onion visitors | Closed. With a list set, the onion address answers `403` to everybody, because every onion visitor arrives from the address of the Tor daemon and none can be told from another. |

- Do not list a whole private range such as `10.0.0.0/8` or `172.16.0.0/12`, nor the server itself. The Tor daemon connects from the address of `docker0` in Compose and from the primary address of the manager in Swarm, and an onion visitor may ask for the clearnet name. Containers sit in the private ranges too.
- In Swarm, OpenResty publishes its ports in host mode, past the ingress network, so an IPv4 client should keep its address. An IPv6 client may arrive with the address of the Docker bridge instead. Check the source address in the access log of OpenResty before you rely on the list there, and never list the bridge.
- The list guards the reverse proxy. Containers that share a Docker network with the agent still reach its ports directly, where the API key and the sign-in protect them.

Inside the container the API and the Webapp listen on `0.0.0.0`, because Docker hands a published port to the bridge address of the container and a listener on `127.0.0.1` would never see it. That opens nothing outside: in production Compose publishes the ports on `127.0.0.1` of the host only, Swarm publishes none, and the reverse proxy stays the one door.

## MCP Client

Hermes consumes MCP; it does not serve one in this deployment. Every MCP server
role that is deployed alongside and marked shared is discovered through
`MCP_DISCOVERED_SERVERS` and rendered into the agent config at
`/opt/data/config.yaml`.

### Configuration

| Property | Value |
| --- | --- |
| Direction | `client` |
| Transport | Streamable HTTP |
| Config file | `/opt/data/config.yaml`, owned by uid 10000 |
| Auth | `Authorization` header per server, from the discovery data |

The config file is rendered with the container user as owner. Rendering it as
root makes the agent fall back to its built-in defaults **silently**, reporting
only that the server is unknown.

Servers whose auth scheme no client renderer can present are filtered out before
rendering, so the config never carries an unusable credential.

### Verification

The end-to-end check of the role proves the configured set: it runs `hermes mcp test <server>` for every configured server and fails when one does not answer.
A successful run reports the negotiated connection and the discovered tool count.
The Playwright spec covers the complementary case, that the agent API holding
the MCP credentials refuses an unauthenticated caller.

### Default state

Off. `mcp.enabled` is false unless an MCP server role is part of the
deployment.

### How to disable

Remove the MCP server roles, or pin `mcp.enabled: false` for this role.
The config then renders with an empty `mcp_servers` map and the verification step
is skipped.
