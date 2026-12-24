# `users` lookup 👥

Contributor-facing rules for the [users.py](../../../../../../plugins/lookup/users.py) lookup plugin.
For general documentation rules such as links, writing style, RFC 2119 keywords, and Sphinx behavior, see [documentation.md](../../../../documentation.md).

## Access Pattern 🎯

The `users` lookup is the ONLY supported runtime entry point for merged user configuration.

- Runtime consumers (roles, playbooks, templates, filter plugins, lookup plugins, tests) MUST read user data via `lookup('users')` or a wrapper that calls it.
- Consumers MUST NOT materialize a top-level `users` fact via `ansible.builtin.set_fact`, `combine`, or any custom aggregation task.
- Consumers MUST NOT reintroduce `group_vars/all/04_users.yml` or any equivalent generated dictionary file.

## Lookup Forms 🧭

| Form | Returns |
|---|---|
| `lookup('users')` | Full merged mapping keyed by the canonical user key. |
| `lookup('users', '<canonical_user_key>')` | Merged entry for that user. Raises when missing. |
| `lookup('users', '<canonical_user_key>', default_value)` | Merged entry, or `default_value` when the entry is missing. |
| `lookup('users', carrier=True)` | `{"key": [...], "users": {...}}`: the full mapping plus the cache key it is valid under. Reserved for the `applications_carrier` action (see below). |

## Play-Scoped Carrier 🧊

The [applications_carrier](../../../../../../plugins/action/applications_carrier.py) action parks the rendered users next to the applications in the non-persistent host variable `_INFINITO_USERS_RENDERED`, at every point listed in [applications.md](applications.md), and `clear: true` drops both carriers. `get_merged_users` serves the carrier to a templated read when its key matches and renders otherwise.

- The key is the applications carrier key plus the token store and `inventory_hostname`: a changed `applications`, `users`, `DOMAIN_PRIMARY`, `SYSTEM_EMAIL_DOMAIN`, `group_names`, token store or host rejects the carrier.
- The token store enters the key as the SHA-256 of exactly the tokens the users are hydrated from: the controller's tokens file until `sys-token-store` loads, the `sys_token_store_users` fact after. Both sources key alike when they hold the same tokens, so loading an unchanged store keeps the carrier, and a touch keeps the key. The carrier action opens the file before it computes the key, so an NFS client keys on revalidated attributes.
- A read without a templar (the raw users inside an applications render) never takes the carrier.
- The carrier is private to the lookup. Consumers MUST NOT read `_INFINITO_USERS_RENDERED`; they keep going through `lookup('users')` or `lookup('config', <app>, 'users.<key>...')`.

## Data Sources 📚

The lookup merges exactly two sources:

1. **Defaults** discovered from every `roles/*/meta/users.yml` in the repository (file root IS the users map; no `users:` wrapper).
2. **Overrides** supplied through the normal Ansible variable `users` in inventory, group vars, host vars, or role vars.

No intermediate merged `users` fact exists besides the carrier above. No other source is consulted.

## Canonical User Key 🔑

- The canonical key is the mapping key used at the file root of `roles/*/meta/users.yml`.
- The canonical key is NOT the rendered `username` field inside the value.
- The canonical key is the same identifier that inventory, group vars, host vars, and role vars MUST use when overriding an entry.
- You MUST NOT introduce a new keying scheme.

## Adding a User Entry ➕

You MUST add new user defaults in the owning role:

1. Create or edit `roles/<role_id>/meta/users.yml`.
2. Add the user at the file root, keyed by its canonical key (no `users:` wrapper):

   ```yaml
   # roles/<role_id>/meta/users.yml
   administrator:
     username: administrator
     roles:
       - admin
   ```

3. Keep generated fields (UID, GID, email, description, password) unset when the shared aggregation logic SHOULD allocate or template them. Set them explicitly only when the role requires a specific value.

The lookup discovers the entry automatically on the next run. No generator step is required.

## Container Users 🐳

Every user a role's container runs as or chowns to MUST come from the role's `meta/users.yml`: the user its Dockerfile creates and the user its upstream base image ships (`www-data`, `node`, ...). Dockerfiles, compose templates, shell files and tasks MUST NOT write a username or uid out; [test_users_from_meta.py](../../../../../../tests/lint/repository/test_users_from_meta.py) enforces it. `root` and uid `0` are exempt.

Such a user carries `scope: container`:

```yaml
# roles/web-app-wordpress/meta/users.yml
www-data:
  username: www-data
  uid: 33
  gid: 33
  scope: container
  accounts: []
```

- The key MUST be the username. Every role whose image ships the same username, uid and gid declares that one user under that one key, with identical content.
- When the username is already the key of another user, such as the platform account `hermes` or the Alpine `www-data` with uid 82, the key MUST be `<username>-<variant>`, where the variant names what sets the user apart (`www-data-alpine`, `hermes-container`), never the role. A container user whose username, uid and gid equal an operating system account in [roles/user/meta/users.yml](../../../../../../roles/user/meta/users.yml), such as `nobody` 65534, uses that key and declares nothing.
- `accounts` MUST be `[]` and `roles` MUST be unset: the entry is never provisioned in any directory, mail provider or inventory. It is a system account, like the operating system accounts (`daemon`, `nobody`, `sshd`, ...) in [roles/user/meta/users.yml](../../../../../../roles/user/meta/users.yml); its uid is whatever the image uses, also inside the regular range.
- `uid` MUST be set, and `gid` when it differs, to the value the image uses. Take it from the image's own Dockerfile or source, never from a guess.
- The entry is exempt from the global username, email and uid uniqueness. Within its role, container users MUST NOT share a username or a uid.
- `scope` accepts no other value; the lookup raises for an unknown one and for any breach above.
- A role-suffix reservation whose name a container user takes as its key stays reserved under `reserved_<name>`.
- The role reads the values through `lookup('users', '<key>').username|uid|gid` in `vars/main.yml` and hands them to the Dockerfile as build arguments, as [svc-runner](../../../../../../roles/svc-runner/vars/main.yml) does.

No key in a role's `meta/users.yml` MAY be the role id or start with `<role>-`: a user carries its general name, which other roles reuse. [test_users_from_meta.py](../../../../../../tests/lint/repository/test_users_from_meta.py) enforces it; `# nocheck: users-key-role-prefix` on the key line accepts a name that only coincides with the role id.

## Overriding a User Entry 🛠️

You MUST override user values through the normal Ansible variable `users`:

```yaml
# group_vars/<group>.yml or host_vars/<host>.yml
users:
  administrator:
    email: admin@example.org
```

- Overrides MUST use the canonical user key.
- Overrides merge recursively on top of role-local defaults.
- Overrides MUST NOT be written back into `roles/*/meta/users.yml`; that file is for defaults only.

## Renaming a User Key 🔀

An inventory pins values, a generated password among them, under the canonical key.
Renaming a key MUST add the old and the new key to `RENAMED_USER_KEYS` in [user_renames.py](../../../../../../cli/administration/inventory/user_renames.py), so `infinito administration inventory provision` moves an entry pinned in `host_vars/<host>.yml` instead of generating a new password, and the inventory validator rejects an inventory that still carries the old key.
The operator follows [Move a Renamed User Key](../../../../../administration/deploy.md#move-a-renamed-user-key-).

## Forwards 📨

A user MAY name another canonical user key in `forward`, so mail to the user also reaches the named user:

```yaml
# roles/user-administrator/meta/users.yml
platform_administrator:
  accounts: [mailbox, identity]
  forward: administrator
```

- `forward` is `''` unless declared, which forwards nothing.
- The named user MUST exist. The lookup raises for an unknown user, for a named user whose entry is no mapping, for a forward to the user itself and for a chain of forwards that loops. Role defaults and inventory overrides are checked alike; a `forward` that is still a Jinja expression is left to the mail provider, which reads it rendered.
- The lookup does not require a `mailbox` account on the named user, because it cannot tell whether the host runs a mail provider. The mail provider requires it.
- [Stalwart](../../../../../../roles/web-app-stalwart/README.md#aliases-and-forwards) honours the forward of every user it provisions an account for: the account keeps the mail and the named user's `email` receives a copy. Its deploy fails when the named user carries no `mailbox` account. A user without a Stalwart account gets no forward from Stalwart.

## Directory-Only Principals 🗂️

`accounts: [directory]` declares a principal an application's LDAP realm can find but nobody can sign in as:

- [`svc-db-openldap`](../../../../../../roles/svc-db-openldap/README.md) creates its entry under the users OU and sets no `userPassword`, so no bind succeeds as it.
- The entry gets none of the auxiliary object classes, so Keycloak's LDAP federation, which only imports entries holding all of its user object classes, never imports it.
- Keycloak's realm seeding skips it, and its username stays in the reserved deny pattern, so nobody can register it.
- Inventory provisioning pins no password for it, and `inventory validate` requires none.
- It is allocated its uid after every other record, so declaring one never moves an existing user's uid.
- `identity` together with `directory` is an ordinary `identity` account.

## What Not To Do 🚫

- You MUST NOT create `group_vars/all/04_users.yml` or any similar generated users dictionary.
- You MUST NOT add a make target, script, or role task whose purpose is to generate, render, merge, or rewrite such a file.
- You MUST NOT key user overrides by `username`; use the canonical key.
- You MUST NOT reintroduce `default_users` or `defaults_users` references; they do not exist anymore.

## Source Of Truth 📌

| File | Purpose |
|---|---|
| [users.py](../../../../../../plugins/lookup/users.py) | Runtime entry point for the `users` lookup. |
| `utils/cache/users/` | Shared aggregation helper package that builds and caches defaults, handles reserved users, UID/GID allocation, and uniqueness validation. Placeholder substitution (DOMAIN_PRIMARY / ORGANIZATION / SOFTWARE_NAME) lives in [users/placeholders.py](../../../../../../utils/cache/users/placeholders.py), the validation of every `forward` in [users/forwards.py](../../../../../../utils/cache/users/forwards.py), the `scope` rules in [users/scope.py](../../../../../../utils/cache/users/scope.py). |
| [carrier.py](../../../../../../utils/cache/carrier.py) | The play-scoped carrier: fact name, `merged_users_cache_key`, and the reader that serves the carried payload. |
| [tokens.py](../../../../../../utils/cache/tokens.py) | The token store the users are hydrated from: the tokens file, the `sys_token_store_users` fact and the digest both cache keys share. |
| [test_users.py](../../../../../../tests/unit/python/plugins/lookup/test_users.py) | Unit tests covering the full-dict, single-entry, override, strict missing, and non-strict missing cases. |

For the related applications pattern see [applications.md](applications.md).
