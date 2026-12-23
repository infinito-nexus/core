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
- To provision an inventory that already exists, run `infinito administration inventory provision` once per host and name the inventory file, the host and its roles as in [Create or Refresh the Inventory](#create-or-refresh-the-inventory-). Without `--host` the command works on `localhost`, and without `--include` it adds the host to every application. Values of a `--vars-file` replace those the inventory holds, so leave the option out to keep them. The command drops the comments of the inventory file; when the roles of the host stay the same, name a scratch copy of the file to keep them.
- The command keeps every password and credential in `host_vars/<host>.yml` and generates the missing ones there. It looks for them in no other file: a user password pinned in `group_vars` counts as missing, and the `users` written to `host_vars` replace those of `group_vars` as a whole. The command encrypts what it generates with the vault password in `<inventory_dir>/.password` and creates that file when it is missing. Pass `--vault-password-file` when the vault password of the inventory lives elsewhere.
- When a canonical user key was renamed, provisioning a host moves the entry in the `host_vars` file of that host to the new key, every pinned value included, before it pins any user password. The renames live in [user_renames.py](../../cli/administration/inventory/user_renames.py). The command refuses a file that holds both the old and the new key; keep the wanted entry under the new key and delete the old one. Rename an old key outside `host_vars/<host>.yml`, such as one in `group_vars`, by hand. The inventory validator fails on an old key under a top-level `users` in any `*.yml` file of the inventory.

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
- `bundled: true` makes every core checkout pull the role, so its tests and service providers are always loaded. `bundled: false` lists it without pulling it; an inventory opts in by naming the role as a group a host joins, without `applications.<role>.custom` and `source`, and the pull then fetches exactly the registry's repository and commit, verified like a bundled role.
- Every field is required; an entry with the deprecated `web-app-cst-` prefix needs only `url`, `version`, `commit` and `path` and is always pulled.
- A listed role needs neither `custom: true` nor a `source` in the inventory. `custom: true` or a `source` on a listed name stops the pull, because the registry wins over an inventory role; declare the plain name to use the pinned official role. Only a deprecated `web-app-cst-` entry still accepts an inventory `source` as an override of its pin.
- The `update-custom-roles` job of [cron-update.yml](../../.github/workflows/cron-update.yml) runs `python -m cli.contributing.update.custom_roles` and opens a PR that moves each pin to the newest release tag of its repository and its commit.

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
