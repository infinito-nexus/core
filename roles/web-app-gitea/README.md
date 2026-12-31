# Gitea

## Description

Boost your development journey with Gitea, a lightweight and energetic self-hosted Git service that offers efficient code collaboration, intuitive version control, and an agile environment for your projects. Ignite your coding spirit, innovate faster, and code with confidence!

## Overview

This role deploys Gitea using Docker. It automates the setup and update processes for your self-hosted Git service, integrating with a central MariaDB for the database. With functionalities for updating, recreating the container, variable management, database access, and shell access to the application container, this role streamlines the management of your Gitea instance. With Hermes Agent or OpenClaw deployed alongside it, the role adds a `gitea-mcp` sidecar and declares it as the MCP server of the deployment: an internal `/mcp` endpoint on the container network plus the Gitea personal access token that MCP clients present.

## Features

- **Lightweight and Fast:** Enjoy a minimal yet efficient Git service tailored for development teams.
- **Efficient Code Collaboration:** Manage repositories and workflows with an intuitive interface.
- **Automated Updates & Re-creation:** Simplify maintenance with automated update and container recreation procedures.
- **Built-in Database Access:** Seamlessly interact with the underlying MariaDB for your Git service.
- **Integrated Configuration:** Easily manage settings via environment variables and Docker Compose templates.
- **Patched OAuth2 callback:** The role builds `gitea_custom` instead of running `gitea/gitea` unchanged. The role [Dockerfile](./files/Dockerfile) compiles the backend from the `gitea-src` tarball of the pinned release with every patch in `GITEA_PATCH_FILES` applied, and replaces `/app/gitea/gitea` in the pinned upstream image. [oauth2/redirect-uri-public-url.patch](./files/patch/oauth2/redirect-uri-public-url.patch) takes the OAuth2 callback URL from the public URL the request arrived on instead of `ROOT_URL`, so an SSO sign-in started on the onion vhost returns to the onion callback. Drop that patch once a Gitea release carries the change.
- **Auth secrets off the command line:** [cli/auth-secrets-from-env.patch](./files/patch/cli/auth-secrets-from-env.patch) lets `gitea admin auth add-ldap|update-ldap|add-oauth|update-oauth` read the LDAP bind password from `GITEA_LDAP_BIND_PASSWORD` and the OIDC client secret from `GITEA_OIDC_CLIENT_SECRET`, so `--bind-password` and `--secret` no longer put them in the gitea process argv, which any host user reads from `/proc`. Drop that patch once a Gitea release reads these values from the environment.
- **Account linking by name only:** [oauth2/account-linking-by-name.patch](./files/patch/oauth2/account-linking-by-name.patch) removes the primary-email step of `ACCOUNT_LINKING=auto`, so an SSO sign-in links only to the account whose name equals its `preferred_username`; a collision on email alone is refused on the sign-in page.
- **Role Mapping:** Every realm user signs in as a regular Gitea user. Members of the `administrator` role group become Gitea administrators and members of the `restricted` role group become restricted users at each sign-in, through the LDAP admin and restricted filters and through the admin and restricted groups of the OIDC source, which reads the groups claim.
- **Directory Profile:** The LDAP source syncs name, mail, SSH keys and the `jpegPhoto` avatar, and accounts from LDAP or OIDC cannot change their username or full name or delete themselves in Gitea.
- **Login methods:** Each sign-in method follows `services.gitea.login.method.<method>.enabled` in `meta/services.yml`:
  - `sso`: the Keycloak OAuth source (`tasks/setup/oidc.yml`, removed by `tasks/cleanup/oidc.yml` when off). With it on, `[oauth2_client] ENABLE_AUTO_REGISTRATION=true` creates the Gitea account at the first sign-in and `ACCOUNT_LINKING=auto` links a Keycloak identity to the existing account of the same username, so directory accounts synced by the LDAP source and the platform administrator sign in through Keycloak without a link page. Both are defaults of `services.gitea.configuration.oauth2_client` (see [Keycloak account linking](#keycloak-account-linking)).
  - `native` and `ldap`: `[service] ENABLE_PASSWORD_SIGNIN_FORM`, on when either is on. The form is shared: local and LDAP accounts sign in through the same form, and Gitea cannot refuse local accounts while LDAP accounts stay allowed. The LDAP source itself follows the `ldap` service and keeps syncing directory profiles in every mode.
  - `2fa`: `[admin] USER_DISABLED_FEATURES=manage_mfa` while off, so no account can enroll TOTP or security keys. While on, `login.method.2fa.enforced: true` sets `[security] TWO_FACTOR_AUTH=enforced`: an account without a second factor still signs in, but reaches no repository by web or API, the platform administrator included, and every page points it to the enrollment until it enrolls one. Variant 2 keeps the enforcement on, so [test-2fa-enrollment.js](./tests/e2e/playwright/test-2fa-enrollment.js) proves this with a probe account, and variants 0 and 1 run its control without the enforcement. The administrator API and the `gitea admin` CLI stay open under the enforcement. The role's default is `false`, so Gitea only offers the second factor: enforcement takes repository access from every individual account without one, token requests included, and the MCP account the deploy provisions has none. An inventory that enforces it loses the MCP server's repository tools. While `2fa` and `passkey` are both off, `manage_mfa` is disabled and the environment sets `TWO_FACTOR_AUTH` empty, because any enforcement would then lock out every account that cannot enroll a second factor. While `2fa` is off and `passkey` is on, the environment carries no `TWO_FACTOR_AUTH`, so the deploy leaves that setting as an admin set it.
  - `passkey`: `[service] ENABLE_PASSKEY_AUTHENTICATION`.
  - `openid2`: `[openid] ENABLE_OPENID_SIGNIN` and `ENABLE_OPENID_SIGNUP` (OpenID 2.0, not the Keycloak source).
  - `registration`: `[service] DISABLE_REGISTRATION` and `ALLOW_ONLY_EXTERNAL_REGISTRATION`. With SSO on and registration off, only the OAuth source registers accounts and the navbar offers no Register entry.
  - With only `sso` on, Gitea redirects `/user/login` straight to the Keycloak source and never renders its own sign-in page.
- **Actions runner:** One switch turns Gitea Actions on and brings one isolated runner. It is off by default. See [Actions runner](#actions-runner).
- **Break-glass:** With the form off, the platform administrator keeps the HTTP API through basic authentication with the local password (`[service] ENABLE_BASIC_AUTHENTICATION` stays on) and the `gitea admin user` CLI inside the container. Setting `services.gitea.login.method.native.enabled: true` in the inventory brings the form back.
- **Sign-in log:** Gitea writes each refused password on the form to its container log with the account and the visitor's address, and each request that does not crash, sign-ins over the API and git included, as an `access:` line with the address and the status, the latter at the log level `info` and below. The log driver of `sys-svc-container` hands both to journald under the tag `web-app-gitea`. `GITEA_LOG_EXPRESSION` in [`vars/main.yml`](./vars/main.yml) drops most messages of a request that hold a line break, a control character, a question mark or a quoted refusal, and a refusal whose typed name holds a blank between other signs or both a line break and a quotation mark, while a crash and the messages of a start, a queue or a cron job stay whole. `journalctl` shows a line with a control character in the typed name only with `--all`. Gitea stores each `GITEA__` variable in the `app.ini` of its volume, so to take the sign-in log back, deploy once with `GITEA__log__logger_0X2E_router_0X2E_MODE=,` and with the variables of `logger.access.MODE`, `ACCESS_LOG_TEMPLATE`, `EXPRESSION` and `REVERSE_PROXY_TRUSTED_PROXIES` set empty; a variable that is only removed stays in force.
- **MCP server contract:** Declares the `/mcp` path over streamable HTTP as an internal, bearer-token-authenticated endpoint served by the `svc-ai-mcp-adapter` instance running as compose service `giteamcp`. The adapter listens on container port `8080` and is never published to a host port or fronted by the public reverse proxy; clients reach it as `http://giteamcp:8080/mcp` on the container network. It is off by default and switches on only where Hermes Agent or OpenClaw is part of the deployment.
- **Adapter in front of the sidecar:** The `gitea-mcp` sidecar runs as compose service `giteamcpupstream` on the role's own network only, so nothing but the adapter reaches it. It answers `initialize` and `tools/list` to any caller because it holds no credential of its own and expects each client to supply a Gitea token per request, which makes it unsafe to expose directly. The adapter is what authenticates: a client presents the `mcp_bearer` credential and is refused with 401 otherwise, and the adapter presents the minted Gitea token upstream via `ADAPTER_UPSTREAM_KEY`.
- **Administrator-issued token:** The role mints a Gitea personal access token named `gitea-mcp` for the `administrator` account with the read-only scope set `read:repository,read:issue,read:user,read:organization,read:notification`, and persists it in the token store MCP clients read. Every deploy asks the API whether the stored token still authenticates, revokes the stale entry under that name, and re-mints when the API rejects it. The deploy fails if the fresh token is rejected too.
- **Read-only tool surface:** The sidecar runs with `-r` and `GITEA_READONLY=true`, which hides every write tool. What remains are the read categories `user`, `repository`, `issue`, `pull_request`, `search`, `file`, `branch`, `tag`, `commit` and `release`, pinned through `GITEA_SCOPES`. Making the instance mutate anything through MCP is an explicit operator change to the command line and the token scopes.
- **Handshake verified against the sidecar:** After minting, the deploy sends a JSON-RPC `initialize` to `http://giteamcpupstream:8080/mcp` with that bearer and fails when the endpoint does not answer.
- **Contract probe:** The `svc-ai-mcp-adapter` probe presents the `mcp_bearer`, asserts the served tool surface matches the pinned contract, and separately asserts that an unauthenticated `initialize` is refused with a 4xx and discloses no tool inventory.
- **Pinned tool surface:** `files/mcp/tools.json` holds the 24 read-only tools captured from the sidecar, pinned twice: `tools.schema_sha256` over the parsed mapping the adapter rehashes at startup, and `adapter.specification_sha256` over the file bytes.

## Further Resources

- [Gitea Official Website](https://gitea.io/)
- [Gitea LDAP integration](https://docs.gitea.com/administration/authentication/)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/TM24gqSHJCqMMQDhS1kxyq)

## MCP Server

Gitea has no built-in MCP server. The role runs the project-owned `gitea-mcp`
package as a sidecar container next to Gitea and points it at the instance over
the container network. Because that sidecar authenticates nothing itself, the
`svc-ai-mcp-adapter` instance sits in front of it and is what clients address.

### Endpoint

| Property | Value |
| --- | --- |
| Transport | Streamable HTTP |
| URL | `http://giteamcp:8080/mcp` |
| Upstream | `http://giteamcpupstream:8080/mcp`, own network only |
| Exposure | `internal`, container network only |
| Implementation | `adapter` |

The image ships no `ENTRYPOINT`, so the compose `command` carries the binary
path followed by its flags.

### Auth

Clients present a Gitea personal access token as `Authorization: Bearer <token>`.
The token is issued against the administrator account and kept in
`sys-token-store`. Its `auth_subject` is `administrator`, so MCP calls run with
administrator rights rather than as the requesting user.

### Tool categories

The sidecar starts with `-r` (read-only) and a scope list covering user,
repository, issue, pull request, search, file, branch, tag, commit and release.

### Default state

Off. `mcp.enabled` is false unless `web-app-hermes`, `web-app-openclaw` or
`web-app-openwebui` is deployed alongside.

### Public vhost

The sidecar is never routed publicly. A bearerless probe of `/mcp` on the public
vhost is answered with an SSO redirect, never with an MCP response.

### How to disable

Remove the MCP client roles from the deployment, or pin
`mcp.enabled: false` for this role. The `giteamcp` service is then not
rendered into the compose file.

## Actions runner

One switch turns Gitea Actions on and brings one runner that builds and tests the code in Gitea. It is off by default. While it is off, Actions is off for the whole Gitea, also for a runner that you registered yourself.

With the switch on, the deploy starts the compose project `gitea-actions` next to Gitea:

- **`actions-runner`** takes jobs from Gitea. It registers itself once and keeps its registration, so a second deploy brings no second runner.
- **`actions-engine`** is a Docker engine of its own. Every job runs in a container in there. The engine runs under gVisor, which the deploy installs, and the deploy fails if the engine runs without it.
- **`actions-egress`** is a proxy and the only way out.

### Turn it on

1. Add this to `host_vars/<host>.yml` of the inventory. Every setting below that starts with `services.` belongs into the same `web-app-gitea` block.

   ```yaml
   applications:
     web-app-gitea:
       services:
         gitea:
           actions:
             enabled: true
   ```

2. Provision the inventory again, which adds the registration token, and deploy. The [deploy guide](../../docs/administration/deploy.md) shows both commands.

The first deploy with the switch on may install gVisor. It then restarts the container daemon of the host once, and with it every container.

### Run a workflow

1. In a repository that is older than the switch, open Settings, Actions, General and tick "Enable Repository Actions".
2. Commit this file as `.gitea/workflows/test.yml`. The folder `.github/workflows` works too.

   ```yaml
   on: push
   jobs:
     test:
       runs-on: ubuntu-latest
       steps:
         - run: echo "It works"
   ```

3. Open the tab "Actions" of the repository to see the run and its log.

- `runs-on` takes `ubuntu-latest` or `ubuntu-24.04` (`services.gitea.actions.labels`).
- An action such as `actions/checkout` comes from `github.com` through the proxy.
- In a job, use `$GITHUB_SERVER_URL` for Gitea. Its public address is closed.

### What a job can reach

| Target | Reachable |
| --- | --- |
| Gitea over HTTP on the container network, with the rights of the job's own token | yes |
| Public addresses on ports 80 and 443, through the proxy in `HTTP_PROXY` and `HTTPS_PROXY` | yes |
| The Docker socket of the host | no |
| Other apps beside Gitea, by name or by address | no |
| The host of Gitea, in swarm mode every node, and every private range | no |
| The metadata address of a cloud | no |
| Gitea over SSH, and every other port outside | no |
| The secrets of the platform and of the runner | no |

The proxy knows the public addresses of these hosts from the hosts themselves and from `networks.internet` in the inventory. If your router or a load balancer holds the address, set `networks.internet.ip4` and `networks.internet.ip6` to it. Without swarm mode, another host of the inventory is a public server like any other: a job reaches its public address on ports 80 and 443.

A job sees the secrets that a repository, an organization or a user stores in Gitea for its workflows, as on GitHub. Everyone who may turn on Actions for a repository can use the runner.

### What does not work

- Another image than the pinned one in `container:` or `services:`.
- An action that runs as a Docker image. Its `action.yml` says `using: docker`.
- `docker build` and every other call to Docker, because a job gets no Docker socket. No setting changes that.
- `actions/cache`. It stores nothing, because there is no cache server.

| What you see | Reason |
| --- | --- |
| "No matching online runner with label" | `runs-on` names another label, or the runner is down. |
| The run waits | Another job runs, a fork needs an approval, or the host has less than 1 GB of free disk. |
| Status 403 | The proxy refuses the target. The public address of Gitea is one of them. |
| A tool finds no network | It ignores `HTTP_PROXY` and `HTTPS_PROXY`. Set the proxy in the tool. |

### Limits of a job

| Limit | Default | Setting |
| --- | --- | --- |
| Time | `1h` | `services.gitea.actions.timeout` |
| Processor | `2.0` | `services.actions-engine.cpus` |
| Memory, with no swap beyond it | `4g` | `services.actions-engine.mem_limit` |
| Processes | `2048` | `services.actions-engine.pids_limit` |
| Disk of the engine, with the job image in it | `10g` | `services.gitea.actions.disk` |
| Days that Gitea keeps a log | `90` | `services.gitea.actions.retention.logs` |
| Days that Gitea keeps an artifact | `14` | `services.gitea.actions.retention.artifacts` |

Write a value in the form of its default, for example `mem_limit: 8g`, and deploy.

Jobs run one after another, so one job has the whole engine. Gitea itself ends every job after 3 hours, so a longer `timeout` has no effect. While the host has less than 1 GB of free disk, the runner takes no job.

`services.actions-job` pins the one image that jobs run in. Its source is [gitea/runner-images](https://gitea.com/gitea/runner-images), under the MIT licence. The container daemon of the host pulls it, through the shared cache if the platform has one. The deploy hands it to the engine as an archive, and the engine pulls nothing from outside.

### Pull requests from forks

A pull request from a fork waits until someone with write access to the Actions of the repository opens the run in the tab "Actions" and clicks "Approve". It runs at once only when its author has that access, is not a restricted user, and nobody without that access triggered the event. Read the workflow before you allow it.

Other events do not wait, as on GitHub. An issue, a comment on an issue or a fork by a stranger starts the workflows that ask for that event, with the code of the default branch. A push to a repository of their own, a fork too, starts the workflows in there.

Three more cases wait here, although an unchanged Gitea starts them at once: the event `pull_request_target`, an author who already has a merged pull request, and a `workflow_run` workflow that follows a held run. [actions/fork-approval.patch](./files/patch/actions/fork-approval.patch) does this.

### Operate the runner

- **Swarm mode:** the runner runs on the manager that deploys the stack. The inventory needs a group `svc-virt-kata` with at least one worker. Gitea does not run on such a worker.
- **Deploy while a job runs:** a deploy that changes the runner or the engine ends the running job. Jobs that wait start afterwards.
- **Deploy that fails while it starts the runner project:** `docker ps -a --filter name=gitea-actions` shows which container is not healthy, and its log names the reason. The runner starts only after the engine and the proxy, and has 15 minutes to report to Gitea.
- **Runner deleted in Gitea, or a new `services.actions-runner.name`:** Gitea learns the runner and its name only at the registration. Turn the switch off and deploy, then turn it on and deploy again. Actions is off for everyone in between.
- **Engine out of disk:** restart the container `gitea-actions-actions-engine-1`. Its disk starts empty.
- **Registration token:** to renew it, remove `secrets.credentials.actions_registration_token` from the `web-app-gitea` block, provision the inventory again and deploy. A token that you reset in Gitea's admin page stops the next registration.
- **A runner of your own:** Actions stays off until you turn the switch on, which brings the runner of this role too. Your runner then goes on with its old registration. If Gitea does not list it any more, register it again. Nothing on this page isolates its jobs, and Gitea gives a job to any runner with its label. With the switch on, Gitea deletes logs older than `services.gitea.actions.retention.logs`, also those from before.
- **Firewall variant of the engine:** `DOCKER_IPTABLES_LEGACY` is set, because the entrypoint of the engine image asks the nft variant for its version and exits under gVisor, which has no nftables.
- **Time limit of the start:** The deploy waits for the project with `--wait-timeout`. A runner that Gitea refuses restarts for ever, and every restart starts its health check anew, so without the limit the deploy would never end.
- **Version of the engine:** `services.actions-engine.version` stays on 29.10.0, and the updates of the repository leave it alone. From 29.10.1 on the engine copies files into a job with the system call `move_mount`, which the gVisor release of `svc-virt-kata` refuses for a file, so no job starts. Before the version moves, check three things with the new engine:
  1. The gVisor release of `svc-virt-kata` accepts that call for a file.
  2. The container `gitea-actions-actions-engine-1` gets healthy.
  3. The browser tests in `test-actions.js` are green with the switch on.

### Turn it off

1. Delete the runs you do not want to keep. Gitea removes old logs and artifacts only while Actions is on, and with the switch off nobody can open or delete a run.
2. Set `enabled: false` and deploy. This removes the containers and the files of the runner and its entry in Gitea. The repositories keep their workflow files.
3. Only then take `web-app-gitea` out of the inventory, if you want to. Nothing else removes the runner.

The host keeps gVisor and the pulled images. Do not delete gVisor by hand: the container daemon does not start when a runtime from its configuration is missing.

## Workspace repositories

An inventory that runs the store sets `services.gitea.workspaces.enabled: true` in its `web-app-gitea` configuration; the role's own value is `false`.
With the switch on, every deploy converges:

- **The organization `workspaces`** (`services.gitea.workspaces.organization`), private, created through `POST /admin/users/store/orgs` so that `store` is the only member of its `Owners` team. Its teams cannot create repositories, so only its owner can.
- **The store account `store`** (`services.gitea.workspaces.store.username`), created with `gitea admin user create --user-type bot`. A bot account has no password at all, so nothing is kept, and the OAuth2 account linking of [account-linking-by-name.patch](./files/patch/oauth2/account-linking-by-name.patch) only links individual users, so an SSO sign-in named `store` never reaches it. The deploy takes away the site admin flag and sets the account's own repository limit to 0, so it cannot create a repository in its own namespace. It is the only owner of `workspaces` and a member of nothing else. A `store` account the deploy did not create, an individual one or one that signs in through an external source, stops the deploy before it changes anything.
- **The store token**, which only `rotate store credentials` mints, through [tasks/utils/store_token.yml](./tasks/utils/store_token.yml). It carries exactly the scopes `write:organization`, `write:repository` and `read:user` (`services.gitea.workspaces.store.scopes`). It comes out of `gitea admin user generate-access-token --raw` on stdout, never on an argv, under `no_log`, and is named `store-<expires_at>`. The rotation writes it to `platform/data/store/gitea` as the two fields `token` and `expires_at`. Gitea gives an access token no expiry of its own, so only the rotation ends a token: each run deletes every store token whose name carries an `expires_at` that has passed, and no other token.

Through the API, the store creates per workspace the repository `workspaces/ws-<id>` and the team `ws-<id>`, adds its own write deploy key and the read-only deploy key whose public half `workspace apply` hands it as `read_key`, and syncs the team's members. Deploy keys work over SSH only, on Gitea's SSH port; the HTTPS remote stays for members.

### Workspace access

- **The team `ws-<id>`** has `permission` `read`, `units_map` `{"repo.code": "read"}` with every other unit `none`, `includes_all_repositories` false and `can_create_org_repo` false, and holds the workspace's repository only.
- **Its members** are the users in the organization groups `Owner`, `Admin`, `Operator` and `Viewer` of the workspace. A user who is only in `Billing` is not in the team, so the private repository stays hidden from them. A member reaches the inventory only through the store, which writes `main` alone.
- **Exactly two deploy keys and no collaborator:** the store's writing key and the read-only key of `workspace apply`; a member reaches the repository through the team only.
- **Every deploy checks it.** After the converge, [tasks/utils/workspaces/check.yml](./tasks/utils/workspaces/check.yml) reads every repository and team of `workspaces` and the account `store` from the database ([files/sql/workspaces-snapshot.sql](./files/sql/workspaces-snapshot.sql)) and fails the deploy, naming the object, when `store` is a site admin, may create a repository of its own, owns one, belongs to another organization or team, or signs in through an external source; when `Owners` holds another member; when a team holds more than `read`, another unit than `repo.code`, all repositories or the right to create one; or when a repository has a third deploy key, a second writing key or a collaborator. A widened grant, by a leaked store token or by hand, therefore stops the next platform deploy.

## LDAP coverage

With `ldap` on and Gitea's own LDAP login method on, [`tests/e2e/playwright/test-rbac-ldap.js`](./tests/e2e/playwright/test-rbac-ldap.js) signs `biber` in through the LDAP authentication source and asserts the administrator and restricted role group mappings. The administrator persona is the local account that [`tasks/01_manager_ops.yml`](./tasks/01_manager_ops.yml) creates with `gitea admin user create`, and Gitea checks its local password, never the LDAP source, so no administrator LDAP scenario exists.

## Persona contract opt-outs

With SSO on, the shared `biber` and `administrator` persona journeys run: `tasks/setup/oidc.yml` registers only the auth source, never a Gitea user, and the OAuth source registers or auto-links their Gitea accounts at the first sign-in through `services.gitea.configuration.oauth2_client` (see [Keycloak account linking](#keycloak-account-linking)).
Without SSO they are opted out via `PERSONA_BIBER_BLOCKED` / `PERSONA_ADMINISTRATOR_BLOCKED` in `templates/playwright.env.j2`, because the shared native persona path probes `/`, `/login`, `/admin` and `/accounts/login/` for a password field while Gitea serves its form at `/user/login` only.

## Keycloak account linking

With the Keycloak source wired, `services.gitea.configuration.oauth2_client` in `meta/services.yml` feeds Gitea's `[oauth2_client]` section:

| Key | Default | Effect |
| --- | --- | --- |
| `enable_auto_registration` | `true` | A Keycloak sign-in without a linked Gitea account creates one instead of showing the link page. |
| `account_linking` | `auto` | An existing individual Gitea account whose username equals the sign-in's name is linked without asking for its password (`login` asks, `disabled` refuses). [account-linking-by-name.patch](./files/patch/oauth2/account-linking-by-name.patch) removes the primary-email step, so a collision on email alone is refused. |
| `username` | `OIDC.ATTRIBUTES.USERNAME` (`preferred_username`) | The Keycloak claim that names the Gitea account. |

Linking by name is safe only because Keycloak refuses self-registration and username edits. Without the Keycloak source the role sets `ENABLE_AUTO_REGISTRATION` to `false` and `ACCOUNT_LINKING` to `login`, so switching SSO off leaves no auto-registration behind in `app.ini`. Override the block in the inventory's `applications.web-app-gitea` to opt out.
