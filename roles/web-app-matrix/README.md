# Matrix

## Description

Step into the future of communication with Matrix, a dynamic and decentralized platform that delivers secure, real-time messaging and collaboration. With robust federation, end-to-end encryption, and versatile bridging support, Matrix enables seamless connections across diverse networks while safeguarding your data.

## Overview

This role deploys a Matrix homeserver and the Element web client. Two deployment flavors are supported, selected via `services.matrix.flavor`:

- `ansible` (default) wraps [matrix-docker-ansible-deploy](https://github.com/spantaleev/matrix-docker-ansible-deploy) (MDAD). MDAD runs ~70 upstream sub-roles to deliver Synapse, Element, every supported bridge, Element Call, and Jitsi. Infinito.Nexus pins MDAD by commit, renders an MDAD inventory from `services.matrix.*` knobs, and disables MDAD's bundled Traefik / Postgres / Redis so the central Infinito services back the stack.
- `compose` is the in-repo Docker Compose stack. It remains installable but receives no new features.

The compose flavor is **deprecated**. New deployments should use the ansible flavor, except on Kubernetes, where `compose` is the default and the only flavor.

## Features

- **Decentralized and Federated:** Connect with a global network of Matrix homeservers, ensuring there is no single point of failure.
- **End-to-End Encryption:** Protect your communications with robust encryption mechanisms to keep your messages private.
- **Interoperability:** Bridge communications with external platforms (Signal, Telegram, Slack, IRC, Discord, Gitter, Twitter, and more) through MDAD-managed appservices.
- **Scalable Architecture:** Designed to handle increasing user loads and message volumes with high performance.
- **Flexible Client Support:** Access Matrix services via modern web clients like Element, plus integrated Element Call and Jitsi video conferencing.
- **One account per person:** The OIDC provider carries `allow_existing_users: true`, so the Keycloak sign-in binds to the account the role registered natively for the same localpart instead of claiming a free one with a counter appended. Keycloak is the only identity provider of the deployment and both identities are rendered from the same user declaration, which is what makes that binding safe.
- **Profile sync:** Synapse takes the localpart, display name and email from the `OIDC.ATTRIBUTES` claims. `sso.update_profile_information` re-applies the display name on every SSO login. The email is bound as a 3PID when the account is created. LDAP sign-ins take the display name from `LDAP.USER.ATTRIBUTES.FULLNAME`.
- **Login methods:** Each sign-in method follows `services.matrix.login.method.<method>.enabled` in `meta/services.yml`, in both flavors:
  - `sso`: the Keycloak entry of `oidc_providers` (`templates/flavor/compose/synapse/homeserver.yaml.j2`, `matrix_synapse_oidc_*` in `templates/flavor/ansible/vars.yml.j2`).
  - `ldap`: the Synapse LDAP password provider of the `ansible` flavor (`matrix_synapse_ext_password_provider_ldap_*`); the `compose` flavor has no LDAP path.
  - `native`: while `sso` is on and both `native` and `ldap` are off, Element's `sso_redirect_options` (`on_welcome_page`, `on_login_page`) hand its welcome and sign-in pages straight to Keycloak, so Element never renders the password form. Synapse keeps password login on its client API, because the platform administrator, the bot accounts and the role-group reconcile sign in with local passwords. The form is shared: local and LDAP accounts sign in through the same Element form, and native off cannot refuse local accounts while LDAP stays on.
  - `registration`: Synapse `enable_registration` (with an email 3PID required, so it needs the email service) and Element's `UIFeature.registration` setting default, which hides the Create account entry.
  - Synapse has no second factor of its own, so `2fa` is not declared.
- **Break-glass:** With SSO on, the platform administrator signs in with the local password through the Synapse client API (`POST /_matrix/client/v3/login`, `m.login.password`), or in Element through `#/login?sso_redirect=false`: Element runs its SSO redirect only when it boots on exactly `#/login` or `#/welcome`.
- **Sign-in log:** Synapse writes the account of every local and LDAP sign-in it checks, refused or accepted, to the container log, which reaches the journal under the tag `web-app-matrix`. In the ansible flavor only Synapse writes there; the bridges, Element, coturn, LiveKit and Jitsi stay in the journal inside the container. Without LDAP the line holds the visitor's address too. With LDAP the provider of Synapse drops the request from its lines and those after it, so `-` stands there, and the address is in the line `Processed request` of the same sign-in; sign-ins through SSO are refused and logged by Keycloak under `web-app-keycloak`. Both flavors load [synapse.log.config.j2](./templates/synapse.log.config.j2), and its format, [synapse_log_format.py](./files/python/synapse_log_format.py), keeps requests to rooms, query strings and line breaks out and every line below the 16 KB at which Docker cuts.
- **Server administrators:** [files/python/rbac_sync.py](./files/python/rbac_sync.py) sets the Synapse admin flag from the `web-app-matrix` `administrator` role through the Synapse admin API, as a host hook of [sys-ctl-mtn-rbac-sync](../sys-ctl-mtn-rbac-sync/) at every deploy and on its timer. Members are promoted, every other admin is demoted. The platform administrator and the role's bot accounts keep the flag.

## Flavors

### `ansible` (default)

Pinned MDAD upstream lives at `services.matrix.upstream.{repo,ref}`. To bump:

1. Update `services.matrix.upstream.ref` in `meta/services.yml` to a newer MDAD commit.
2. Run `make compose-deploy mode=reinstall apps=web-app-matrix full_cycle=true variant=0`.
3. Iterate `mode=update` for follow-up adjustments.

MDAD knobs are rendered from `templates/flavor/ansible/vars.yml.j2`. Central-service consumers (postgres, redis, mailu, keycloak, openldap) are wired automatically when their `services.<name>.enabled` toggles are true.

**Runner-container encapsulation.** MDAD's `ansible-playbook setup.yml` invocation runs inside a dedicated sub-container (image: `services.matrix.runner.image`, built from `files/flavor/ansible/runner/Dockerfile`). This isolates MDAD's Ansible runtime from the Infinito-Nexus deploy container's Ansible, so MDAD can pin its own `ansible-core` / `community.docker` / `community.general` versions without colliding with Infinito's. The runner mounts:

- `/var/run/docker.sock`, so MDAD-launched containers land in the same Docker daemon as the rest of the stack
- `/etc/systemd/system`, `/run/systemd`, so MDAD's `systemctl` calls target the deploy container's systemd
- `/matrix`, MDAD's data and config root
- the MDAD checkout at `{{ MATRIX_MDAD_DIR }}`, a read-write working copy

`/usr/local/bin` is NOT bind-mounted, even though MDAD writes a few helper scripts there. The runner's `ansible-core` lives at `/opt/ansible/bin/` (out of the way) to keep the option open, but mounting the deploy container's `/usr/local/bin` over the runner causes a Python ABI mismatch segfault (host Python is built differently from `python:3.13-slim`). MDAD's host-side helper scripts are not invoked by the deploy flow.

A `mount --make-rshared /` runs once in the deploy container before the runner starts, because MDAD's systemd units bind-mount `/matrix/synapse/storage` with `bind-propagation=slave`, which requires shared/slave propagation on the source.

**Federation.** Synapse serves the `client` and `federation` resources on one listener. OpenResty serves the Synapse domain on 443 and, as `default_server`, on `services.synapse.ports.public.federation`, and the role writes `/.well-known/matrix/server` into the well-known directory of its server name, which the redirect vhost of that domain (`web-opt-rdr-domains`) serves, so server discovery delegates to the Synapse domain on 443. The `<server_name>:8448` fallback only answers where OpenResty runs in the host network (compose); in swarm OpenResty publishes 80 and 443 only.

**Registry proxy.** When the stack's docker daemon pulls through a registry proxy (the local registry cache), the runner's nested daemon uses the same proxy via a `docker.service` drop-in and, when the outer daemon trusts the cache's CA, fetches that CA from the proxy before it starts.

**Image mirror.** The nested daemon pulls anonymously, so MDAD's Docker Hub images (`hif1/heisenbridge`, `joseluisq/static-web-server` and `livekit/livekit-server`) are declared as mirror-only `mdad_*` entries in `meta/services.yml` and handed to MDAD through the `image` lookup. Production pulls them from Docker Hub; CI pulls the GHCR mirror copies, like every other declared image.

**Nested host network.** Synapse, Element, coturn, LiveKit, its JWT service and Heisenbridge run in the host network of the nested Docker daemon, so they address each other over `127.0.0.1`; Heisenbridge's homeserver URL and its appservice URL in the registration are set accordingly. Jitsi keeps MDAD's own `matrix-jitsi` network and publishes its web port to the runner.

**Switching from compose.** Before MDAD runs, [carry_over_compose_data.sh](./files/flavor/ansible/carry_over_compose_data.sh) copies the compose flavor's signing key and media store from the `synapse_data` volume into `matrix_mdad_matrix`, at the paths `vars.yml.j2` pins for MDAD (`matrix_synapse_config_dir_path`, `matrix_synapse_media_store_path`), owned by `MATRIX_SYNAPSE_UID`/`MATRIX_SYNAPSE_GID`. Each item is copied only into an empty target; a key or media MDAD already holds is kept, and the compose volume is left untouched. The task prints one `SKIPPED`, `KEPT` or `COPIED` line per item; the signing key lines name the key ids.

### `compose` (deprecated)

Set `services.matrix.flavor: compose` to opt in. Tasks live under `tasks/flavor/compose/`, templates under `templates/flavor/compose/`. Existing volumes and credentials are reused, so in-place deploys need no migration.

**Kubernetes.** The ansible flavor starts a second Docker with all rights inside one container, which no pod may do. On Kubernetes `services.matrix.flavor` therefore defaults to `compose`, and a deploy that sets `ansible` stops at the check in [`tasks/00_core.yml`](tasks/00_core.yml). What only the ansible flavor has is missing there: LDAP sign-in, Element Call, Jitsi, Hookshot, Heisenbridge and the usage exporter. When Synapse already knows an account, the declared password reaches the database through Synapse's own pod ([`files/python/realign_user_password.py`](files/python/realign_user_password.py)). Kubernetes is not enabled for this role yet.

## Schema

The swarm deploy chain across both flavors:

```mermaid
flowchart TD
    subgraph node["swarm manager node"]
        prx["openresty<br/>(443 host-published)"]
        dnsm["node resolver<br/>*.domain → 127.0.0.1"]
        subgraph runner["MDAD runner container (ansible flavor)<br/>privileged, nested docker"]
            syn["synapse<br/>(host-netted in nested docker)"]
        end
        stack["matrix stack services (compose flavor)<br/>matrix_synapse, matrix_element, mautrix-*"]
    end
    kc["keycloak_keycloak<br/>+ one-shot realm import job"]

    role["web-app-matrix tasks"] -- "renders config/mautrix/*/{config,registration}.yaml<br/>and compose.yml, notify: swarm deploy" --> flush["meta: flush_handlers<br/>(before the Synapse wait)"]
    flush -- "docker stack deploy<br/>(both files as secrets)" --> stack

    syn -- "OIDC discovery via<br/>--add-host issuer → subnet .1" --> prx
    prx -- "vhost auth.*" --> kc
    dnsm -. "127.0.0.1 only valid<br/>for host processes" .-> node

    verify["CI verifier (03_wait_converge.sh)"] -- "workload: node-local →<br/>skip service poll" --> role
```

## Bridge matrix

Set per-bridge flags under `services.matrix.plugins.<bridge>: true|false` in `meta/services.yml`. Conservative defaults: `mautrix_{signal,telegram,twitter,slack}`, `appservice_irc`, `heisenbridge`, `discord`, `gitter`, `hookshot` ON; `whatsapp`/`facebook`/`instagram`/`googlechat`/`sms` OFF.

The ansible flavor maps each true flag to the matching `matrix_<bridge>_enabled` MDAD var; the compose flavor builds the `MATRIX_BRIDGES` loop from the enabled `mechanism: bridge` addons (see Addons below).

## Addons

The mautrix network bridges are declared in
`meta/addons/` as `mechanism: bridge` addons
(requirement 026, Decision 13). Each is `required: false` and **disabled by default**; its
per-network DB password and its appservice `as_token`/`hs_token` pair are referenced from
[`meta/secrets.yml`](./meta/secrets.yml) `credentials:`, never inlined. The role renders each
bridge's `config.yaml` and the matching Synapse `registration.yaml` from the same tokens.

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| `mautrix-whatsapp` | `bridge` | disabled | external network |
| `mautrix-telegram` | `bridge` | disabled | external network |
| `mautrix-signal` | `bridge` | disabled | external network |
| `mautrix-slack` | `bridge` | disabled | external network |
| `mautrix-meta` | `bridge` | disabled | external network |
| `hookshot-gitlab` | `bridge` | follows `services.gitlab.enabled` | `gitlab` |
| `hookshot-jira` | `bridge` | never: `services.jira.enabled` is pinned off because `web-app-jira` is end of life (see [lifecycle.md](../../docs/contributing/design/role/services/lifecycle.md)) | `jira` |
| `hookshot-webhooks` | `bridge` | follows `services.n8n.enabled` | `n8n` |
| `hookshot-feeds` | `bridge` | disabled | RSS, no partner role |
| `jitsi` | `module` | follows `services.jitsi.enabled` | `jitsi` |
| `baibot` | `addon` | follows `services.matrix.plugins.chatgpt` | `litellm` |
| `synapse-usage-exporter` | `addon` | follows `services.prometheus.enabled`, and only on `amd64` | `prometheus` |

The compose flavor derives `MATRIX_BRIDGES` from the enabled bridge addons'
`config:` blocks that declare a `bridge_name`; the enabled/disabled split is
exercised by the compose variant in [`meta/variants.yml`](./meta/variants.yml).
Coverage is via `test-bridge-roster.js`.

The three cross-role addons follow their partner's service flag instead of a
static default, except where the partner is end of life: `services.jira.enabled`
is a literal `false` that no inventory can turn on, so `hookshot-jira` stays
declared and dormant. `hookshot-gitlab` and `hookshot-jira` select which
[matrix-hookshot](https://github.com/matrix-org/matrix-hookshot) connections the
ansible flavor configures, on top of the `services.matrix.plugins.hookshot`
knob that decides whether MDAD deploys the bridge at all. `jitsi` writes
[Element's](https://github.com/element-hq/element-web/blob/develop/docs/jitsi.md)
`jitsi.preferred_domain` so conference widgets open on the co-deployed
`web-app-jitsi` instance: the compose flavor writes it into
`element.config.json`, the ansible flavor overrides MDAD's
`matrix_client_element_jitsi_preferred_domain` and the matching `.well-known`
client property. Which of the two stacks serves is decided by
`services.jitsi.shared`: shared means `web-app-jitsi` provides it and MDAD's own
jitsi role stays off, unshared means MDAD raises web, prosody, jicofo and jvb
inside the runner container and owns the client config itself. The unshared
branch serves on `matrix_server_fqn_jitsi`, which needs a routed domain before
it is reachable from outside the runner. Per-addon specs live under
`tests/e2e/playwright/addons/`.

`services.matrix.plugins.hookshot` follows the deployment of the partners its
connection addons bind, so the bridge comes up wherever `web-app-gitlab` or
`web-app-n8n` is deployed. The four `hookshot-*` addons then select which
connections MDAD configures through `matrix_bridge_hookshot_<kind>_enabled`;
`generic` and `feeds` are upstream defaults the addons drive explicitly.
`hookshot-feeds` has no partner service of its own, so enabling it alone does
nothing: without `web-app-gitlab` or `web-app-n8n` the bridge it configures is
never deployed. Pin it in a round that already carries one of them.

A bridge addon names the upstream switches it drives under
`config.upstream_flags`, next to its `bridge_name`. The ansible flavor renders
that list; one addon may drive several switches, as `mautrix-meta` does for
MDAD's separate Messenger and Instagram roles.

`services.matrix.plugins.chatgpt` is the single switch for the AI surface in
both flavors: the compose flavor renders `matrix-chatgpt-bot`, the ansible
flavor enables `baibot`. Both reach the model through `svc-ai-litellm` with the
role's `litellm_api_key`, and MDAD creates the `baibot` account itself from
`matrix_user_creator_users_auto`, so no account provisioning step is needed.
That account creation runs only under the `ensure-matrix-users-created` tag,
which `services.matrix.playbook_tags` carries between `setup-all` and `start`;
drop it and baibot starts without an account to log in to. `bootstrap.sh`
stops an installed `matrix-synapse.service` before the playbook, and the
account creation starts it again on the configuration the playbook has just
rendered.

`synapse-usage-exporter` turns Synapse's metrics listener on and publishes it on
the `matrix-mdad` container's own interface. The outer Prometheus joins this
role's docker network and scrapes the DiD container by name, which is why
`services.prometheus.native_metrics` resolves its `service_key` and `port` per
flavor: `synapse:9000` for the in-repo compose stack, `matrix:9100` for the
MDAD stack where the homeserver runs one docker layer deeper.

The addon declares `architectures: [amd64]` in
[`meta/addons/synapse-usage-exporter.yml`](./meta/addons/synapse-usage-exporter.yml),
which states what MDAD's unconditional source build cannot produce on arm64.
`MATRIX_ADDON_SYNAPSE_USAGE_EXPORTER_ENABLED` intersects that list with
`STACK_HOST`'s architecture, so an arm64 round deploys the rest of the stack
and hands MDAD `matrix_synapse_usage_exporter_enabled: false`.

## Conferencing

`services.matrix.conferencing.element_call` and `services.matrix.conferencing.jitsi` toggle MDAD's Element Call / Jitsi stacks (ansible flavor only). Both default to true.

Jitsi serves clearnet only. `services.jitsi.enabled` therefore defaults to false on a tor node and on an onion-primary homeserver, also when the tor provider runs on another node of the swarm. An inventory that sets it to true for an onion-primary homeserver stops the deploy with an error that names the conflict and `applications.web-app-matrix.services.jitsi.enabled`.

## Playwright specs

In addition to the persona and CSP specs:

- `test-element-call.js` opens the Element home view and verifies a call-widget control surfaces when `services.matrix.conferencing.element_call=true` (skipped otherwise).
- `test-bridge-roster.js` probes the Synapse `/_matrix/client/v3/profile/{bot}` endpoint for every enabled bridge and fails on 5xx (skipped when no bridge is enabled).
- `test-rbac-profile.js` checks the admin flag of the administrator and of biber through the Synapse admin API, and checks that an OIDC login of biber overwrites a stale display name and has bound biber's email.
- `test-device-verification.js` signs the administrator in on two devices with `services.element.force_verification` on and SSO off, and checks that the recovery key confirms the second one. The key lives in the memory of the run only, so every run first resets the digital identity of the administrator with the password, and a recovery key created by hand stops working. While the setting is on, `templates/playwright.env.j2` sets `INFINITO_PLAYWRIGHT_NO_CAPTURE=true`, so the run records no trace, screenshot or video that could show the key.
- `test-login-methods.js` checks with SSO on that Element's `config.json` carries the SSO redirect and the registration default, that `#/login` lands on Keycloak, and that the administrator still signs in through the Synapse password API.

## LDAP coverage

With `ldap` on and `sso` off, [`tests/e2e/playwright/test-rbac-profile.js`](./tests/e2e/playwright/test-rbac-profile.js) signs `biber` in through the Synapse LDAP auth provider and asserts the display name from the directory full name. The administrator persona is the Synapse administrator that [`tasks/flavor/compose/utils/stack_host_provisioning.yml`](./tasks/flavor/compose/utils/stack_host_provisioning.yml) registers natively with `register_new_matrix_user -a`. An administrator sign-in through the LDAP auth provider is a follow-up.

## Further Resources

- [Matrix Official Website](https://matrix.org/)
- [Matrix Documentation](https://matrix.org/docs/)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/ARJ2WC3qqcZAFe8oj2ux9V)
