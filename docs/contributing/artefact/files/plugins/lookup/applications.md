# `applications` lookup 📦

Contributor-facing rules for the [applications.py](../../../../../../plugins/lookup/applications.py) lookup plugin.
For general documentation rules such as links, writing style, RFC 2119 keywords, and Sphinx behavior, see [documentation.md](../../../../documentation.md).

## Access Pattern 🎯

The `applications` lookup is the ONLY supported runtime entry point for merged application configuration.

- Runtime consumers (roles, playbooks, templates, filter plugins, lookup plugins, tests) MUST read application data via `lookup('applications')` or a wrapper that calls it.
- Consumers MUST NOT materialize a top-level `applications` fact via `ansible.builtin.set_fact`, `combine`, or any custom aggregation task.
- Consumers MUST NOT reintroduce `group_vars/all/05_applications.yml` or any equivalent generated dictionary file.

## Lookup Forms 🧭

| Form | Returns |
|---|---|
| `lookup('applications')` | Full merged mapping keyed by `application_id`. |
| `lookup('applications', '<application_id>')` | Merged entry for that application. Raises when missing. |
| `lookup('applications', '<application_id>', default_value)` | Merged entry, or `default_value` when the entry is missing. |
| `lookup('applications', carrier=True)` | `{"key": [...], "applications": {...}}`: the full mapping plus the cache key it is valid under. Reserved for the `applications_carrier` action (see below). |
| `lookup('applications', lazy=True)` | The full mapping, which renders an application on its first read. For a plugin, a task or a template that reads named applications only: an application that nobody reads is never rendered, so its render errors stay unseen. |
| `lookup('applications', paths=(('services', 'tor'),))` | The full mapping cut to the named key paths of every application, which renders nothing else. For lookup plugins that read a few keys of every role. |
| `lookup('applications', every_role='<why>')` | The full merged mapping. A plugin that reads whole applications of every role states the reason here. |

A plugin that runs the lookup without terms MUST pass `lazy`, `paths` or `every_role`. A render of every role costs seconds of CPU in each forked task worker, so [test_whole_applications_map.py](../../../../../../tests/lint/filesystem/python/test_whole_applications_map.py) reports a call that passes none of them, and an `every_role` whose plugin only reads applications by name.

## Data Sources 📚

The lookup merges exactly two sources:

1. **Defaults** discovered from each role's per-topic meta files: `roles/*/meta/server.yml`, `roles/*/meta/rbac.yml`, `roles/*/meta/services.yml`, `roles/*/meta/volumes.yml`, plus `roles/*/meta/secrets.yml` (post-`apply_schema()`). Variants from `roles/*/meta/variants.yml` deep-merge over the assembled per-role payload. See [layout.md](../../../../design/role/services/layout.md).
2. **Overrides** supplied through the normal Ansible variable `applications` in inventory, group vars, host vars, or role vars.

No other source is consulted.

## Play-Scoped Carrier 🧊

Ansible forks a fresh worker process for every task. The in-process cache inside `get_merged_applications` therefore never survives from one task to the next, and every task that touches the lookup would render the full tree again (about 16 to 23 seconds per task on a CI runner, measured on the workspace jobs).

The constructor stage renders once through the [applications_carrier](../../../../../../plugins/action/applications_carrier.py) action and parks the result together with its cache key in the non-persistent host variable `_INFINITO_APPLICATIONS_RENDERED` (the action calls `lookup('applications', carrier=True)`). Every later worker inherits that variable at fork time; `get_merged_applications` serves it whenever the key still matches and renders only when it does not (a changed `applications`, `users`, `DOMAIN_PRIMARY`, `SYSTEM_EMAIL_DOMAIN` or `group_names`).

- `tasks/stages/01_constructor.yml` renders once for the bootstrap section, in every deploy mode, right after the `networks` and `service_provider` merges and the `add_host` placements, so the `update` role, the pre-flight checks and the package batch share one render with the `group_names` and `groups` a role sees. Moving it before the placements bakes stale values into the play. The stage-wide task after the token store serves that render while its key still matches, so the carried user records can predate the token store (see the token rule below).
- The carrier is parked again after every role in `tasks/utils/setup/role.yml`, after every nested application load in `tasks/utils/load/app.yml`, and after every store write in `roles/sys-token-store/tasks/write_many.yml`, which `write.yml` runs for a single token. The first two run on every host of the include, also on hosts the loaded role skips. A re-park whose key still matches serves the carried payload without rendering.
- The action renders with `application_id` removed from its variables, and `get_merged_applications` binds `application_id` to each application while it renders that application's tree. A template under `applications.<application_id>` therefore always reads its own role as `application_id`, and every consumer-aligned `lookup('tls', ...)` in it aligns to that role, whichever role parks the carrier. A lookup that takes its consumer from `application_id`, such as `lookup('sso', application_id, ...)` in a `meta/services.yml` key, resolves the declaring role.
- The token store is not part of the key: a store write keeps the applications carrier and re-renders only the users carrier (see [users.md](users.md)).
- The action registers the carriers in the layer `set_fact` writes, never as `ansible_facts`: `get_vars` deep-copies the fact cache before every task, and the carrier is the whole rendered tree. A reader that finds a carrier in `ansible_facts` but not among the variables raises `CarrierInvisibleError` instead of rendering again.
- The action masks its own result: the carrier is the whole rendered tree with every application's credentials, so it never reaches a log regardless of `MASK_CREDENTIALS_IN_LOGS`.
- User records inside the payload are the token store's state at render time, which can predate every store write of the play. Readers of tokens MUST go through `lookup('users', ...)` or `lookup('config', <app>, 'users.<key>...')`, both of which key the users on the current token store. Application config MUST NOT derive a value from a token.
- The action parks the users carrier `_INFINITO_USERS_RENDERED` at the same points, after the applications render; `clear: true` drops every carrier. See [users.md](users.md).
- With `provider_view: true` (the stage-wide park only), a host that is not the onion-serving mail provider host also parks `_INFINITO_PROVIDER_VIEW_RENDERED`: the applications tree of its own variables under the provider host's `group_names` and `NETWORK_MODE`, keyed like the applications carrier plus `[provider host, NETWORK_MODE]`. It is kept while the parked one or the provider host's own carrier still matches.
- The carriers are private to the lookups. Consumers MUST NOT read `_INFINITO_APPLICATIONS_RENDERED`; they keep going through `lookup('applications')`, which is what makes the carrier transparent. Only `lookup('email')` reads the provider host's `_INFINITO_APPLICATIONS_RENDERED` and its own `_INFINITO_PROVIDER_VIEW_RENDERED`, and only to hand the matching one to `lookup('domains')`.
- These carriers are the only materialised merged views a play MAY hold. The rule against a top-level `applications` fact above is unchanged.

## Adding an Application Entry ➕

You MUST add new application defaults in the owning role:

1. Create or edit the appropriate `roles/<application_id>/meta/<topic>.yml` files (`services.yml`, `server.yml`, `rbac.yml`, `volumes.yml`, `secrets.yml`). See [layout.md](../../../../design/role/services/layout.md) for the per-topic content.
2. The role directory name is the `application_id`. For example `roles/web-app-mailu/meta/services.yml` is exposed as `applications['web-app-mailu'].services`, `roles/web-app-mailu/meta/server.yml` as `applications['web-app-mailu'].server`, and so on.
3. Keep all application-scoped defaults (services, server settings, RBAC, volumes, credentials schema) inside those role-local meta files.

The lookup discovers the entry automatically on the next run. No generator step is required.

## Overriding an Application Entry 🛠️

You MUST override application values through the normal Ansible variable `applications`:

```yaml
# group_vars/<group>.yml or host_vars/<host>.yml
applications:
  web-app-mailu:
    server:
      domains:
        canonical:
          - mail.example.org
```

- Overrides MUST use the canonical `application_id` as the key.
- Overrides merge recursively on top of role-local defaults.
- Overrides MUST NOT be written back into `roles/*/meta/*.yml`; those files are for defaults only.

## What Not To Do 🚫

- You MUST NOT create `group_vars/all/05_applications.yml` or any similar generated applications dictionary.
- You MUST NOT add a make target, script, or role task whose purpose is to generate, render, merge, or rewrite such a file.
- You MUST NOT introduce an alternative key source. The `application_id` is always the role directory name.
- You MUST NOT filter applications inside the lookup. The lookup returns the full set; filtering by enabled or allowed apps stays a caller concern (for example [applications_current_play.py](../../../../../../plugins/lookup/applications_current_play.py)).

## Reference Files 📌

| File | Purpose |
|---|---|
| [applications.py](../../../../../../plugins/lookup/applications.py) | Runtime entry point for the `applications` lookup. |
| [applications.py (cache)](../../../../../../utils/cache/applications.py) | Shared aggregation helper that builds and caches defaults (`get_application_defaults`, `get_variants`, `get_merged_applications`). |
| [carrier.py](../../../../../../utils/cache/carrier.py) | The play-scoped carrier: fact name, `merged_applications_cache_key`, and the reader that serves the carried payload. |
| [test_applications.py](../../../../../../tests/unit/python/plugins/lookup/test_applications.py) | Unit tests covering the full-dict, single-entry, override, strict missing, and non-strict missing cases. |

For the related users pattern see [users.md](users.md).
For the per-role matrix-variant list that backs `applications` when more than one shape exists, see [variants.md](../../../../design/variants.md) (deploy-time mechanism) and [variants.md](../../role/variants.md) (file format).
