# Hermes Agent

## Description

[Hermes Agent](https://hermes-agent.nousresearch.com/) is an agent runtime from Nous Research that runs tool-using agent sessions against OpenAI-compatible model backends. In gateway mode it serves an OpenAI-compatible HTTP API, where clients address the agent with the same request shape they use for a plain model. It also ships a web dashboard for chat, sessions, scheduled jobs, skills, configuration and keys.

## Overview

This role deploys Hermes Agent in gateway mode as a Docker service, published behind the reverse proxy on its own subdomain, with its compose service pinned to the isolating runtime that the Kata & gVisor role selects for the host. The OpenAI-compatible API answers on the subdomain. The web dashboard is optional and off by default; switched on, it takes the subdomain root and the API stays under `/v1/` and `/health`. The API server is protected by a generated bearer key, and when the LiteLLM Gateway is part of the deployment the agent's model endpoint is pointed at that gateway with a per-consumer virtual key. Agent state lives in a named volume that the Backup Docker Volumes service captures when it is enabled.

## Features

- **OpenAI-compatible gateway:** The container starts the agent with the `gateway` command and answers OpenAI-style `/v1` requests on its own subdomain.
- **Bearer-key API server:** The API server is gated by a generated `API_SERVER_KEY`, and calls to `/v1/models` without that key are rejected.
- **Optional web dashboard:** With `services.webui.enabled` set, the dashboard runs inside the agent container and is published on the subdomain root. It is off by default. See [Web dashboard](#web-dashboard).
- **Dashboard sign-in:** The dashboard carries a password form backed by a generated credential of this role in every deployment, because it refuses to bind to a non-loopback address while no auth provider is registered. With Keycloak deployed, the OAuth2 proxy admits the administrator and MCP groups in front of it, and an HTTPS realm adds an OIDC button beside the form.
- **Corporate design:** With the design service deployed, the dashboard and its sign-in page render the corporate palette, logo and title in light and dark mode.
- **Isolating runtime:** The compose service is pinned to Kata Containers when hardware virtualization and the Kata shim are present, and to gVisor otherwise.
- **Gateway-routed models:** With the LiteLLM Gateway deployed, the agent's model base URL points at that gateway and authenticates with a per-consumer virtual key. `config.yaml` then pins `model.provider: ollama-cloud` and `model.default` to the gateway alias in `services.hermes.model`, or to the platform chat model when that is empty, so the chat works without `/model`. `services.hermes.codex` is off; an inventory that sets `enabled: true` and a `model` puts `model.provider: openai-codex` first and the gateway model under `fallback_providers`.
- **MCP client contract:** With Home Assistant deployed, the role declares the MCP client side of the platform contract as an internal streamable-HTTP client with a read-only tool policy. Every discovered server is rendered into `config.yaml` under `mcp_servers` in the agent's `HERMES_HOME`, with the bearer referenced as `${env:<ROLE>_MCP_TOKEN}` so the config file carries no secret. The deploy then runs `hermes mcp test` per server and fails when one does not answer.
- **Persistent agent data:** Agent state is stored in a named volume mounted at `/opt/data`, which the Backup Docker Volumes service captures without stopping the container.
- **Health endpoint:** A `/health` endpoint reports the runtime status and backs the container healthcheck.

## Further Resources

- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/PUxq9QvoaTxiHSvdkRsR71)

## Web dashboard

### Switch

The dashboard is controlled by `services.webui.enabled` and is off by default. Set it in the inventory and redeploy:

```yaml
applications:
  web-app-hermes:
    services:
      webui:
        enabled: true
```

| Switch | Subdomain root | Published container ports | Dashboard environment, theme and design carriers |
| --- | --- | --- | --- |
| Off | API server, like every other path | `8642` | None |
| On | Dashboard | `8642` and `9119` | Rendered |

With the switch on, the reverse proxy splits the subdomain by path:

| Path | Target | Protection |
| --- | --- | --- |
| `/` | Dashboard on container port `9119` | Dashboard sign-in, behind the OAuth2 proxy when Keycloak is deployed |
| `/v1/`, `/health` | API server on container port `8642` | `API_SERVER_KEY` |

The Playwright tests that need the dashboard run only while `WEBUI_SERVICE_ENABLED` is true. With the switch off, one test asserts that the root serves no dashboard and that `/v1/models` still answers.

### Sign-in

`HERMES_DASHBOARD_BASIC_AUTH_USERNAME` carries the administrator username and `HERMES_DASHBOARD_BASIC_AUTH_PASSWORD` the generated credential `secrets.credentials.webui_password` of this role. Both are rendered in every deployment: the dashboard refuses to bind to a non-loopback address while no auth provider is registered, and without them the container port never listens.

| Deployment | In front of the dashboard | Dashboard sign-in page |
| --- | --- | --- |
| Keycloak deployed, HTTPS realm | OAuth2 proxy, administrator and MCP groups only | Password form plus the OIDC button from `HERMES_DASHBOARD_OIDC_ISSUER` and `HERMES_DASHBOARD_OIDC_CLIENT_ID` |
| Keycloak deployed, plaintext `.onion` realm | OAuth2 proxy, administrator and MCP groups only | Password form; the dashboard's OIDC provider takes an HTTPS issuer only, so the role renders no OIDC variables |
| Keycloak absent | Nothing | Password form |

Read the password from the inventory at `applications.web-app-hermes.secrets.credentials.webui_password`. The platform administrator password is not part of the agent container environment.

### Configuration

`/opt/data/config.yaml` is rendered by the deploy, mounted at `/opt/seed/config.yaml` and copied onto the data volume by `/etc/cont-init.d/00-seed-config` before the gateway starts, so the gateway and the dashboard can write it. The copy runs on every start, so a setting changed in the dashboard lasts until the next deploy. Change the inventory to persist one.

`services.hermes.bot_desktop.location` (`auto`, `terminal` or `gateway`) becomes `bot_desktop.placement` in `config.yaml`; the inventory key avoids the name `placement`, which `meta/services.yml` reserves for swarm node pinning. `auto`, the default, lets Hermes follow its terminal backend; when that backend is a remote host without a desktop stack (Xvnc, Xfce), the browser and computer-use desktop fail there. `gateway` keeps the desktop in the agent container whatever the terminal backend. Any other value fails the deploy naming the three.

### Corporate design

| Carrier | Content |
| --- | --- |
| `/opt/data/dashboard-themes/corporate.yaml` | Dashboard theme that reads the `--design-*` tokens: `palette`, `typography` and `layout` for surface, text, font and radius, `colorOverrides` for the status colors, `componentStyles` for the sidebar and header surface, `customCSS` for the primary action, navigation states, baked utility colors and plugin colors. `dashboard.theme` pins it as the default. |
| Role stylesheet | The sign-in page, which is rendered outside the theme system, and the logo in the dashboard sidebar and mobile header while the corporate theme is chosen. |
| Design script | Sets the title and the favicon and mirrors the mode of a chosen built-in theme into `data-design-theme`. |

The corporate theme follows the light or dark mode of the browser. Another theme chosen in the theme switcher renders its own palette.

## Terminal Modes

`services.hermes.terminal.mode` decides where the agent's terminal runs:

| Mode | Terminal | Instance account |
| --- | --- | --- |
| `sandbox` (default) | Inside the agent container, under the isolating runtime | None |
| `user` | Over SSH into the instance the role deploys to, as `services.hermes.terminal.user` (`hermes`) | Locked password, the comment `Hermes terminal of web-app-hermes`, the generated `secrets.credentials.terminal_ssh_key` as its only authorized key, no sudo |
| `root` | As `user` | As `user`, plus `NOPASSWD: ALL` in `/etc/sudoers.d/hermes`, validated with `visudo -cf` |

With `user` or `root`, `config.yaml` sets `terminal.backend: ssh` towards `host.docker.internal`, the container gets that host alias and the private key as the secret `/run/secrets/hermes-terminal-key`, and the terminal starts in `services.hermes.terminal.local_dir` (`/srv/hermes-local`), where Hermes keeps its own changes. With the vault on, the deploy also attaches the key to the vault entry `Hermes/terminal`. In `sandbox`, `config.yaml` carries no `terminal` section, so the agent keeps its local backend.

- **Boundary guard:** The deploy refuses `root` before any change unless the target reports `ansible_virtualization_role: guest` with `ansible_virtualization_type` `lxc` or `kvm`. That type check alone admits any container or VM; what binds `root` to an instance of `svc-virt-incus` is N1: the deploy asserts the snapshot certificate that only `svc-virt-incus` pushes into its instances, and takes a snapshot through it before it creates the account or grants sudo, so a certificate the Incus host does not trust fails the deploy. The refusal names the detected role and type.
- **Switching down:** Leaving `root` removes `/etc/sudoers.d/hermes` whatever it holds and the retention rule of the sudo I/O log; the logs already written stay in place. `sandbox` also removes the account with its home, even while one of its processes runs, together with `services.hermes.terminal.local_dir` and the key file of the container. The account is recognised by its comment, which it cannot change itself because its password is locked; an account named `hermes` with another comment stays untouched. Switching down removes the rights the role granted, nothing more: whatever the agent set up itself while it was root, such as another sudoers file, a cron job or a changed comment, is undone by restoring an N1 snapshot taken before.
- **N1 snapshots:** With `user` or `root` the deploy requires `services.hermes.terminal.snapshot.api` and `snapshot.server_certificate` unless `snapshot.required` is `false`. That switch exists for an Incus host that cannot issue the snapshot certificate yet, such as Debian's Incus 6.0.4: the terminal then runs with no restore point, so whatever the agent breaks with sudo stays broken. Once `snapshot.api` is set, the certificate is required whatever `snapshot.required` says. `snapshot.server_certificate` is the path of the Incus server's PEM certificate on the instance. The instance then snapshots itself through the Incus API before every deploy and daily (`snapshot.schedule`), with the snapshot certificate `svc-virt-incus` pushes to `/etc/infinito/incus-snapshot/` when the instance has `snapshot_certificate: true` on the Incus host. The client trusts only the pinned server certificate and prints an `ALERT:` line when the snapshot fails, a connection or TLS failure included. The certificate can create snapshots only, so the host helper rotates them: set `snapshot_keep: 7` on the instance there.
- **N2 sudo I/O log:** In `root` mode sudo records input and output of every session under `services.hermes.terminal.sudo_log_dir` (`/var/log/sudo-io`), readable by root only. A `systemd-tmpfiles` rule removes entries older than `services.hermes.terminal.sudo_log_retention_days` (30) on its daily clean run.
- **N3:** The deploy stays authoritative; every run reconciles the account, the key and the rights.
- **N4:** CPU, memory and disk limits are those the Incus host declares for the instance.

`services.hermes.bot_desktop.location` (`auto`, `terminal` or `gateway`) becomes `bot_desktop.placement` in `config.yaml`, which the container seeds again on every start; the inventory key avoids the name `placement`, which `meta/services.yml` reserves for swarm node pinning. `auto`, the default, lets Hermes follow the terminal backend: with `user` or `root` that is the SSH host, which carries no desktop stack (Xvnc, Xfce), so the browser and computer-use desktop fail there. `gateway` keeps the desktop in the agent container whatever the terminal mode. Any other value fails the deploy naming the three.

Roll back to a snapshot on the Incus host with `incus snapshot restore --diskonly --project home-<instance> <instance> <snapshot>`, or from inside the instance by creating the snapshot `restore-to-<snapshot>`, which the host helper serves.

## Credential Vault

With `services.hermes.vault.enabled`, Hermes keeps its own credentials in a KeePassXC database in its own Nextcloud, by default `/Credentials/<account>.kdbx` of the account `services.hermes.vault.user` (the `hermes` platform user when empty) at `services.hermes.vault.url`.

### Set-up

1. Create a Nextcloud app password for the agent's account, or let the agent's account password `account_password` stand in for it (see [Agent Account](#agent-account)).
2. Put it and a master password into the inventory and redeploy:

```yaml
applications:
  web-app-hermes:
    secrets:
      credentials:
        vault_nextcloud_app_password: "<app password>"
        vault_master_password: "<master password>"
    services:
      hermes:
        vault:
          enabled: true
          url: https://cloud.example.org
```

The deploy writes both values into the 0600 secret `/run/secrets/hermes-vault-bootstrap` of the agent container and creates the database when none exists; an existing one stays untouched. The image adds `keepassxc-cli`, and the plugin `infinito-vault` gives the agent the tool `credential_vault`: list, show without the password, add with a generated password, edit, import an environment variable as an entry's password (`import_env` with `entry` and `variable`), and delete. `import_env` accepts only the names in `services.hermes.vault.importable_env` (default `[GITHUB_TOKEN]`, rendered as the JSON list `HERMES_VAULT_IMPORTABLE_ENV`), creates the entry when missing or replaces its password, hands the value to `keepassxc-cli` over stdin, and refuses an unlisted name or an unset or empty variable; the answer names the entry and the variable, never the value. `share_upload` (with `entry` and `path`) lets the agent hand out an upload-only, password-protected public link to one of its Nextcloud folders: it accepts only the folders in `services.hermes.vault.shareable_paths` (default `[]`, rendered as `HERMES_VAULT_SHAREABLE_PATHS`), generates the link password itself, creates the share over the Nextcloud OCS API and stores the password in `entry` and the link in `<entry>-link`, both as the entry's password, so neither reaches the agent; the answer names the entries and the share id only. A share whose secrets cannot be stored is revoked again, so no link stays live that nobody can look up. A delete passes Hermes' approval gate first (a `pre_tool_call` hook): the agent waits until the operator approves it in the dashboard or on Matrix, and a timeout counts as a refusal. `services.hermes.approvals.mode` defaults to `manual`, so no guardian model can approve in the operator's place; `off` skips every approval, this delete included, and `cron_mode: approve` lets cron jobs run flagged commands too. Give an agent `off` only where its terminal is a sandbox you can roll back. Every write downloads the database with its ETag and uploads it with `If-Match`; on HTTP 412 it merges the newer database with `keepassxc-cli merge` and retries, so a concurrent edit by the operator survives. A server that sends no ETag gets no write. Every write and confirmation is logged without values to `/opt/data/logs/vault.log`.

Trust boundary: the bootstrap secret belongs to the agent's own uid, so the agent can read it outside the tool, through its local terminal in `sandbox` or through Docker with `root`. The vault is the agent's own store; the approval gate and the tool's password masking guard against accidents, not against an agent a prompt injection has taken over. Whoever enables the vault accepts that the agent can open, copy and delete the whole database.

`services.hermes.vault.register` is off. An inventory that turns it on next to the vault adds the plugin `vault-mirror` with the tool `browser_vault_sync`: `sync` copies a KeePass entry with a user name and URL into Hermes' browser vault, bound to that URL, so `browser_vault_fill` signs in without the human prompt `browser_vault_save_login` needs; `register` generates a password for a new account, stores it in KeePass and mirrors it. The agent then signs in and creates accounts on its own, so turn it on only for an agent the operator trusts with that.

Services read their credentials at start-up: `services.hermes.vault.exports` maps an environment variable to an entry, for example `GITHUB_TOKEN: GitHub/token`, and the agent's `secrets.command` source exports the entry's password before the gateway starts.

### Sharing and revocation

Share the database file from the agent's Nextcloud with the operator's account and open it there with KeePassXC and the master password. Revoking the app password in Nextcloud, or changing the master password, stops every access of the agent at once.

## Agent Account

The credential `account_password` is the password of the agent's own account on the SSO domain, the account `services.hermes.vault.user` and `services.hermes.matrix.user` name. With it alone the operator hands the agent its whole identity: the Matrix gateway signs in with it while `matrix_access_token` is empty, and the vault reaches Nextcloud with it while `vault_nextcloud_app_password` is empty. Both services must accept a password login for the account (Matrix `m.login.password`, Nextcloud basic auth), which an LDAP-backed account does and an SSO-only or two-factor account does not; a dedicated token or app password then stays the way in. An app password is revocable on its own, the account password only by changing it.

## Matrix

With `services.hermes.matrix.enabled`, the agent's Matrix gateway signs in as `services.hermes.matrix.user` on `services.hermes.matrix.homeserver`, answers the users in `services.hermes.matrix.allowed_users`, and is off by default. Its access token comes from the credential `matrix_access_token` when the inventory sets it on this role, so the gateway runs without the vault. While that credential is empty, the gateway signs in with `account_password` (`MATRIX_PASSWORD`) and Hermes fetches the token itself; without both, the agent reads the token from the vault entry `services.hermes.matrix.entry` (`Matrix`), which requires the vault.

## Telegram

With `services.hermes.telegram.enabled`, the agent's Telegram gateway signs in with the bot token in the credential `telegram_bot_token` and answers only the numeric Telegram user IDs in `services.hermes.telegram.allowed_users`. The deploy refuses an enabled gateway without the token or without allowed users. It is off by default.

## GitHub

The credential `github_token` is a token of the agent's own GitHub account. When it is set, the agent's container receives it as `GITHUB_TOKEN`, which `gh` and other GitHub API clients read; empty, the agent has no GitHub access. With an SSH terminal (`user` or `root` mode) Hermes passes `GITHUB_TOKEN` on over `SendEnv` (`terminal.env_passthrough`), and a `Match User` drop-in lets the terminal host's sshd accept exactly that variable for the terminal account, so commands in the terminal reach GitHub too without the token ever landing on the terminal host's disk. Give the account only the rights its work needs, for example a classic token with the `public_repo` scope that forks and opens pull requests but owns no repository of the operator.

## Charter

With `services.hermes.charter.enabled`, the agent takes its persona and rules from a Git repository instead of Hermes' default identity. It is off by default; the deploy refuses it without `repository`, `branch` (`main`) and `path` (`inner`).

```yaml
applications:
  web-app-hermes:
    services:
      hermes:
        charter:
          enabled: true
          repository: https://github.com/kevinveenbirkenbach/walle.git
```

On every container start `/etc/cont-init.d/00-sync-charter` runs before the image's `01-hermes-setup`. The first start clones the branch shallow into `/opt/data/charter`; later starts fetch it and hard-reset that clone onto the branch, discarding anything changed in it, because it is a read-only mirror. Every `*.md` file of `path` is then copied into `/opt/data`, the agent's `HERMES_HOME`: Hermes reads `SOUL.md` from there only, and the setup hook seeds its starter persona only while none exists. Hermes discovers `AGENTS.md` in the terminal's working directory, not in `/opt/data`, so a charter keeps its rules in `SOUL.md` and its procedures as skills: a non-empty `skills` names a directory of the repository whose skill folders replace `/opt/data/skills/charter` on every start, where Hermes loads each one only when a task needs it.

| Start | Outcome |
| --- | --- |
| Branch reachable | Clone at the branch head, copies refreshed |
| Branch unreachable, earlier clone present | The earlier charter stays, an `[infinito] CHARTER:` line goes to stderr |
| No clone and branch unreachable, or no `SOUL.md` in `path` | The hook fails and `S6_BEHAVIOUR_IF_STAGE2_FAILS=2` stops the container, so the agent never runs with the default persona |

The deploy fails unless `/opt/data/SOUL.md` in the running container equals the one in the clone.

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

The dashboard lists the configured servers on its MCP page. The configured set
is proven at deploy time: the deploy runs `hermes mcp
test <server>` for every configured server and fails when one does not answer. A
successful run reports the negotiated connection and the discovered tool count.
The Playwright spec covers the complementary case, that the agent API holding
the MCP credentials refuses an unauthenticated caller.

### Default state

Off. `mcp.enabled` is false unless an MCP server role is part of the
deployment.

### How to disable

Remove the MCP server roles, or pin `mcp.enabled: false` for this role.
The config then renders with an empty `mcp_servers` map and the verification step
is skipped.
