# Deploy Guide 🚀

Use this guide to create inventories, run a full deploy, and redeploy an existing environment with `infinito` commands only. The audience is the operator running deploys against a managed (production or staging) host. Contributors iterating on a local development stack should follow [Local Deploy](../contributing/actions/deploy.md) instead.

## Full Deploy 📦

Create or refresh the inventory first, then deploy against the generated inventory file.

### Create or Refresh the Inventory 📝

```bash
infinito administration inventory provision /etc/infinito.nexus/inventories/production \
  --inventory-file /etc/infinito.nexus/inventories/production/devices.yml \
  --host localhost \
  --vars-file inventories/<env>/default.yml \
  --include 'web-app-nextcloud,web-app-keycloak'
```

### Run the Deploy 🛠️

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --log /etc/infinito.nexus/logs \
  --diff \
  -vv
```

## Redeploy 🔁

When you need to redeploy after changes, repeat the same two `infinito` commands:

1. Re-run `infinito administration inventory provision ...` to refresh the inventory file and included app list.
2. Re-run `infinito administration deploy dedicated ...` against the same inventory file.

## Address Migration 🚚

A release that moves role networks to other subnets leaves the networks of a running host on their old ones. The pre-flight of the next deploy moves the ones that no container of another application uses, and refuses the deploy when any other one is left, naming each network. Deploy every application once with `--migrate`:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --migrate
```

Before the network check of the pre-flight, the migration stops the containers of every compose stack in `/opt/compose/` that has a container on a moved network, gives each moved network its new subnet and starts the same containers again. It removes no container and no volume, so the deploy finds every application of the old release running and can read its data before it updates it. When a network cannot move, the migration restores it, starts the containers again and ends the deploy. A network of an application that the deploy leaves out moves too when only stacks of this deploy use it; otherwise it stays as it is. On a host whose networks match their subnets, `--migrate` changes nothing.

In Swarm mode every node of the swarm MUST be in the play. The manager writes down the services of every stack with a service on a moved overlay network, removes them, creates the overlay networks on their new subnets and then the same services again. Until they are back, `/var/lib/infinito-node/preflight/swarm-services.json` on the manager holds them, readable by root only, and the next deploy with `--migrate` finishes an interrupted migration from it. Every node stops its compose stacks on moved networks with `compose down`, which keeps named volumes and bind mounts, and the deploy starts them again. When `NETWORK_IP_FAMILIES` changed, the migration also gives every node a `docker_gwbridge` of the new flavor, see [IPv6](configuration/ipv6.md#swarm-).

The migration refuses:

- a stack on a moved network that the deploy does not start again, such as the stack of an application `--id` leaves out. Add the application to `--id` or deploy without it;
- a container on a moved network that no compose stack in `/opt/compose/` and no swarm stack holds. Stop and remove it, then deploy with `--migrate` again;
- a swarm service outside every stack that the migration would have to stop. Remove it with `docker service rm`, then deploy with `--migrate` again.

In Swarm mode an anonymous volume does not follow its container. The roles keep their data in named volumes, so this concerns only a container you added yourself.

## Rotate Credentials 🔑

To replace the generated secrets of one or more apps, renew them in the inventory, then redeploy those apps:

```bash
infinito administration inventory credentials reset \
  --inventory-dir /etc/infinito.nexus/inventories/production \
  --schema --include web-app-nextcloud --backup
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --id web-app-nextcloud
```

- `reset` renews every value `meta/secrets.yml` generates. It keeps values a role pins with `rotatable: false` (encryption keys whose data a new value would make unreadable).
- Values the operator supplied with `credentials --set` (algorithm `plain`, such as external API keys) are stored encrypted and are cleared by `reset`. Set them again with `infinito administration inventory credentials --set … --force` before the redeploy (`--help` lists its arguments).
- Add `--users` to renew user passwords as well; `--except administrator` keeps a user or an app untouched.
- `--backup` keeps the previous `host_vars` file next to it, readable by its owner only. After a leak it still holds the leaked values: delete it once the redeploy passed.
- The redeploy applies the new values. Anything outside the stack that uses an old value (API clients, webhooks, mail clients) needs the new one; there is no grace window.

## Inventory Notes 📒

- Keep one inventory directory per environment.
- Store the password file next to the inventory file.
- Update `--include` whenever the target app set changes.
- Use a `--vars-file` that matches the target environment. Production deploys MUST NOT point at the development sample file.
- `infinito administration inventory validate <inventory directory> --limit <host>` checks an inventory without a deploy. It works out the managed settings of every application and names each that fails, and every generated credential the inventory lacks. It prints keys, never values, and changes nothing. Run it after each change of an inventory and before each update; a deploy runs the same check first.
- `infinito administration inventory provision` moves a user entry whose canonical key was renamed to its new key, every pinned value included, before it pins any password, and removes an entry that no role uses any more. Both lists live in [user_renames.py](../../cli/administration/inventory/user_renames.py). It refuses a file that holds both the old and the new key; keep the wanted entry under the new key and delete the old one. The inventory validator fails on an old key until the inventory is provisioned again.
- A new inventory runs the `standard` IP flavor and needs a global IPv6 address on the host; see [ipv6.md](configuration/ipv6.md) for the flavors and what each one needs.

## Custom Roles 🧩

An inventory MAY deploy application roles that live in their own, possibly private, repositories.

### Declare 📝

A custom role is an inventory group with a normal role name of any category, such as `web-app-security-check`; a host joins it like any other group. The former `web-app-cst-<name>` prefix still works but is deprecated, and every pull prints one warning per such role. Its application values mark it and name its source:

```yaml
applications:
  web-app-cst-security-check:
    custom: true
    source:
      url: git@github.com:infinitonexus/php-landingpage.git
      version: v1.4.0
      path: ansible/roles/web-app-cst-security-check
```

- `url` is a Git URL over HTTPS or SSH. During development an absolute local directory MAY stand in for it; without `version` its working tree is copied, uncommitted changes included.
- `version` is a tag or a full commit SHA. A branch is refused.
- `path` is the role directory inside the repository. Its name and the `application_id` in its `vars/main.yml` MUST equal the group.
- Values MUST be literal strings; Jinja is not rendered.
- The name MUST NOT be held by an in-tree role or by an entry of the registry below, entity name included; the pull stops naming the role and the fix.

### Registry 📌

[official_roles.yml](../../meta/official_roles.yml) lists the official roles. One entry has this shape:

```yaml
web-app-example:
  url: https://github.com/example/i8-role-example.git
  version: v1.0.0
  commit: 0123456789abcdef0123456789abcdef01234567
  path: roles/web-app-example
  description: Example application.
  infinito:
    version: v17.0.0
    commit: 89abcdef0123456789abcdef0123456789abcdef
  license: MIT
  maintainer: example
  status: verified
  verified:
    run: https://github.com/example/i8-role-example/actions/runs/1 # nocheck: url -- example run, submit requires the github.com host of url
    at: 2026-12-16
    jobs_sha256: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
  bundled: true
```

- `url`, `version` and `path` follow the inventory `source` above, with two limits: `url` MUST be the `https` URL of a public repository without credentials, and `version` MUST be a release tag `vX.Y.Z` or `X.Y.Z`. A moving tag such as `latest`, a prerelease, a branch and a commit are refused. A private role, and every role that needs SSH, stays in the inventory.
- `commit` is the full 40-hex commit the tag resolves to; an annotated tag counts by the commit it peels to. A tag that resolves to another commit stops the pull with a message naming the role and both commits, like `pip --hash`.
- `infinito` names the core release tag and commit the role was verified against, `license` an SPDX id of [licenses.yml](../../meta/licenses.yml), `status` one of `verified`, `incompatible` and `deprecated`, and `verified` the verify run, its date and the sha256 of its job list.
- `bundled: true` makes every core checkout pull the role, so its tests and service providers are always loaded. `bundled: false` lists it without pulling it; an inventory opts in by naming the role as a group a host joins, without `applications.<role>.custom` and `source`, and the pull then fetches exactly the registry's repository and commit, verified like a bundled role, unless the inventory runs [a fork of it](#run-your-own-fork-of-an-official-role-).
- Every field is required; an entry with the deprecated `web-app-cst-` prefix needs only `url`, `version`, `commit` and `path` and is always pulled.
- A listed role needs neither `custom: true` nor a `source` in the inventory. `custom: true` or a `source` on a listed name stops the pull, because the registry wins over an inventory role; declare the plain name to use the pinned official role, or [run your own fork of it](#run-your-own-fork-of-an-official-role-). Only a deprecated `web-app-cst-` entry still accepts an inventory `source` as an override of its pin.
- The `update-custom-roles` job of [cron-update.yml](../../.github/workflows/cron-update.yml) runs `python -m cli.contributing.update.custom_roles` and opens a PR that moves each pin to the newest release tag of its repository and its commit.

### Run Your Own Fork of an Official Role 🍴

An inventory MAY run a role the registry lists from a fork, for example while a change waits for the original to take it:

```yaml
applications:
  web-app-example:
    fork:
      url: https://github.com/<account>/i8-role-example.git
      version: v1.1.0
```

- The entry MUST lie under a top-level `applications` in a `*.yml` file of `group_vars` or `host_vars`, like the one of a private role.
  The pull overlooks an entry in a file with another suffix or under `vars` of the inventory file, and places the pinned original without a message.
- `url` follows the `source` above.
  During development an absolute local directory MAY stand in for it, without `version`.
- `version` MUST be a release tag `vX.Y.Z` or `X.Y.Z`, or a full 40-hex commit.
  Any other tag, for example `v1.1.0-rc.1`, is refused; name its commit instead.
  Core pins no commit for a fork, so a release tag its owner moves brings the new code with the next inventory pull; a full commit rules that out.
- `fork` takes no `path`, because the role stays in the directory the registry entry names.
- `fork` stands alone: it MUST NOT share the role with `custom: true` or a `source`.
- A role the registry lists with `bundled: false` still needs a host in its group.
- A role inside core and a private role cannot be forked this way, and the pull stops before it fetches anything.
  Change a role inside core in a fork of core, and point the `source` of a private role at your repository.

Core has neither pinned nor verified the fork, so you answer for its code yourself.
One checkout holds one copy of a role: a `fork` in the `host_vars` of one host applies to every host the checkout deploys.

The pull prints one line per fork with its commit and the pin it stands in for, and `infinito administration roles list` shows that pin in the column `FORK OF`.
It warns, and goes on, when the `infinito.yml` of the fork names another core release than the one that runs, or none.

To go back, delete the `fork` entry and pull with the inventory again, or deploy; the pinned original replaces the fork, even a newer one.
`make roles-pull` without `inventory` keeps the fork, and so do `make test` and `make lint`; each of them warns that its checks read the fork.
Run `make roles-clean` and then `make roles-pull` to check the pinned original.
For a role with `bundled: false` those two only remove the fork; delete the entry and pull with the inventory to get the original.

To offer the change to the original, open a pull request from your fork to the repository the registry entry names in `url`.
Once its maintainers release the change and the registry pins that release, update core and delete the `fork` entry.

### Pull 🔄

`infinito administration deploy dedicated` and `infinito administration deploy swarm` pull the pinned and the declared roles into `roles/` of the controller's checkout before they read any role. Pass `--skip-pull` to deploy the roles already placed. The same steps run on their own:

```bash
make roles-pull inventory=/etc/infinito.nexus/inventories/production/devices.yml
infinito administration roles list
make roles-clean
```

`make roles-pull` without `inventory` places only the pinned roles that are missing or were placed from another pin, and removes nothing; a role an inventory placed stays. `make test`, `make lint` and `make compose-up` run it that way first, so the first run of a checkout needs network access to the pinned repositories and every later one none.

A pull stages every role outside `roles/` and changes `roles/` only when all of them passed, so a refused pull leaves it as it was. It replaces or removes only the directories it placed itself, whose marker names them, and refuses a declared name that meets a symbolic link, a hand-placed directory or a copy of a placed role. `make roles-clean` removes every role directory the pull placed and reports every other `roles/web-app-cst-*` entry it leaves in place. The pull writes each placed path into `.git/info/exclude` of the checkout and `make roles-clean` removes it again, so a pulled role never enters a core commit; the tracked `.gitignore` is never changed. A committed role directory that carries the pull marker fails a lint.

The pull also records the version the source repository declares at the pinned commit, or in a local checkout: `Cargo.toml`, else `pyproject.toml`, else `package.json`. A role pins the images its own repository publishes with it, so no release has to bump them by hand:

```yaml
security-check:
  image: ghcr.io/infinito-nexus/security/web
  version: "{{ lookup('role_version', 'web-app-cst-security-check') }}"
```

For a pinned `version` the pull also records the full commit SHA it resolved. A role that builds its application from its own repository checks out `{{ lookup('role_commit', '<group>') }}` instead of a tag, so the build runs exactly the pinned code even if a tag moves. A local source records no commit, and the lookup fails for it.

A role with an `sso` service declares its row of the back-channel logout table in [web-svc-logout's README](../../roles/web-svc-logout/README.md) in its own repository's `meta/services.yml`, as `sso.backchannel` with the string values `logout` (starting with `yes` or `no`), `endpoint`, `documentation` and `session`, while its `sso.flavor` fills the flavor cell. Quote every value, because YAML reads a bare `yes` or `no` as a boolean, a bare number as an integer, and an unquoted `-` does not parse; an empty cell, `to verify` or `TBD` in any cell and an unknown key are refused, and `sso.backchannel` on a core role is a finding, since a core role keeps its row in the README.

For the local compose stack, `INFINITO_EXTRA_MOUNTS=<dir>[,<dir>]` mounts each directory read-only at the same path into the `infinito` container, so a local `url` resolves inside it.

### Private Repositories 🔐

Git fetches with the SSH agent or the SSH configuration of the controller, so a deploy key goes into the agent or into `~/.ssh/config`:

```text
Host github-landingpage
  HostName github.com
  User git
  IdentityFile ~/.ssh/landingpage-deploy-key
  IdentitiesOnly yes
```

The declaration then uses `url: github-landingpage:infinitonexus/php-landingpage.git`. A `url` that embeds a password or token is refused without being echoed, and a fetch that would ask for credentials fails instead of prompting.

For CLI installation prerequisites, see the [Installation Guide](installation.md).
For the local development deploy flow (make targets, matrix variants, single-variant pinning), see [Local Deploy](../contributing/actions/deploy.md).
