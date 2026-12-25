# 026 - Unified Addon Syntax

## User Story

As a contributor to Infinito.Nexus, I want every role that ships application-level extensions to declare them through one unified `meta/addons/` contract (one file per addon), instead of today's per-app spelling (`addons`, `plugins`, `extensions`, `modules`, `mu_plugins`) scattered across `meta/services.yml`, `vars/main.yml`, and `tasks/`, so that addons are discoverable, lintable, and testable with a single schema, and so that any addon that bridges into another role declares that dependency explicitly through a service flag in `meta/services.yml`.

## Background

The repository already deploys role-level extension units, but each role spells the same concept differently and stores it in a different place:

- [web-app-friendica](../../roles/web-app-friendica/) calls them `addons` and inlines them under `friendica.addons` in [meta/services.yml](../../roles/web-app-friendica/meta/services.yml).
- [web-app-odoo](../../roles/web-app-odoo/) calls them `modules` (split `core` / `optional`) under `odoo.modules` in [meta/services.yml](../../roles/web-app-odoo/meta/services.yml).
- [web-app-nextcloud](../../roles/web-app-nextcloud/) calls them `plugins` and keeps one file per plugin under `vars/plugins/`.
- [web-app-wordpress](../../roles/web-app-wordpress/) calls them `plugins` (and separately `mu_plugins`) under `tasks/plugins/`.
- [web-app-mediawiki](../../roles/web-app-mediawiki/) calls them `extensions` and hard-codes the list in [vars/main.yml](../../roles/web-app-mediawiki/vars/main.yml).
- [web-app-xwiki](../../roles/web-app-xwiki/) calls them `plugins` (with nested `items[].id` + `version`) under `xwiki.plugins` in [meta/services.yml](../../roles/web-app-xwiki/meta/services.yml).
- [web-app-joomla](../../roles/web-app-joomla/) builds a single OIDC `plugin` in [tasks/08_oidc_plugin.yml](../../roles/web-app-joomla/tasks/08_oidc_plugin.yml).
- [dsk-gnome-extensions](../../roles/dsk-gnome-extensions/) calls them `plugins`/`extensions` and loops over `services.gnome-extensions.plugins`.

The [per-role meta layout](../contributing/design/role/services/layout.md) already lists `addons`, `plugins`, and `modules` among the keys *inlined* under the primary service entity. This requirement promotes that concept to a first-class, per-file `meta/addons/<addon_id>.yml` topic (one file per addon, file root IS the addon spec), the same move requirement 011 made for `meta/info.yml` and requirement 008/009 made for other meta topics.

A recurring property of these extensions is that many of them exist **only to bridge into another role**: `ldapauth` and `user_ldap` bridge to `svc-db-openldap`; `sociallogin`, `oidc-authenticator`, `OpenIDConnect`, `plg_system_keycloak`, and the WordPress OIDC plugin bridge to the SSO provider (`web-app-keycloak`); `wp-discourse` bridges to `web-app-discourse`; XWiki's `ai-llm` extension bridges to `web-app-litellm`. Today that bridge is implicit. This requirement makes it explicit: **an addon that bridges to another role MUST declare the bridged service, and that service MUST be present in the role's `meta/services.yml`.**

## Confirmed Decisions

These choices are settled at requirement creation time and bound the implementation. Re-opening any of them MUST be recorded in the implementing PR.

1. **One file per addon.** Addon definitions live under `roles/<role>/meta/addons/`, one file per addon at `meta/addons/<addon_id>.yml`. The file-root convention applies per file: the file content IS the addon spec, with no wrapping `<addon_id>:` key (the filename stem supplies the addon id); all files are collected into `applications.<role_id>.addons` keyed by `<addon_id>` (see [layout.md](../contributing/design/role/services/layout.md)). The materialised path is `applications.<role_id>.addons.<addon_id>`, read via `lookup('config', application_id, 'addons.<addon_id>')`.
2. **Unified schema, native mechanism preserved.** Every addon entry uses one schema across all roles. The app-native term is retained only as the `mechanism` field (`addon`, `plugin`, `mu_plugin`, `extension`, `module`, `bridge`). Tasks keep using the upstream installer for that mechanism; only the *declaration* is unified. App-specific runtime configuration is carried under an opaque `config:` mapping that only the owning role's tasks interpret, so the surrounding schema stays uniform while each addon keeps its full per-addon payload. Each `meta/addons/<addon_id>.yml` is therefore the single source for both the declaration and the runtime config: where a role previously split the enable/disable declaration from a per-addon config payload (e.g. Nextcloud's `vars/plugins/`), both move into that addon's `meta/addons/<addon_id>.yml` file and the superseded per-addon config files are deleted by the migration.
3. **Bridges are explicit and validated.** When an addon itself integrates with another role, it MUST list the bridged service key under `bridges:`. Each listed key MUST resolve to a service block already declared in the same role's `meta/services.yml`. Lint fails otherwise. Front-door auth gates such as oauth2-proxy are not addon bridges unless the addon itself talks to that service. **Two distinct meanings of "bridge" exist and MUST NOT be conflated:** the `bridges:` *field* names an in-repo cross-role service dependency (e.g. an addon that talks to `svc-db-openldap`), whereas `mechanism: bridge` marks an addon that *is* a network/appservice bridge to an external system (e.g. a Matrix mautrix bridge to WhatsApp/Telegram). A single addon MAY be both: a `mechanism: bridge` addon MAY also declare a `bridges:` dependency on an in-repo service it relies on.
4. **No new secret store.** Any credential an addon needs continues to be declared in [`meta/secrets.yml`](../contributing/design/role/services/layout.md) `credentials:` and read via `lookup('config', application_id, 'secrets.credentials.<name>')`.
5. **Enable state defaults to off; deliberately-wired integrations auto-enable with their partner.** `enabled` is optional and defaults to `false` unless `required: true` is set. An addon that bridges a service MUST derive its effective enablement from that service's `enabled` flag (never a duplicated group-membership expression), so a deliberately-wired cross-role integration activates automatically whenever its partner role is co-deployed (`services.<target>.enabled` is true) and stays off otherwise. Any credential an addon needs is declared in `meta/secrets.yml` `credentials:` and read via `lookup('config', application_id, 'secrets.credentials.<name>')` (Decision 4): auto-generated where possible, or supplied through the same credentials mechanism's manual-entry path where the operator must enter the secret. There is no separate opt-in exception: auto-enable-with-partner holds, and an operator-entered credential resolves through `credentials` like any other. This auto-enable-with-partner rule is distinct from update-automation-discovered addons (Decision 10), which are added hard-off.
6. **Required addons are explicit, and install failure is gated by `required`.** Every addon carries a boolean `required` field (default `false`). Core components that are part of the deployed app contract, such as Odoo's core modules, use `required: true`: they are always installed, MAY omit `enabled`, and MUST NOT set `enabled: false`. The field also governs install-failure behaviour: when an addon's installation fails, a `required: true` addon MUST hard-fail the play (the deploy stops), while a `required: false` addon MUST only emit a warning, skip that addon, and let the play continue.
7. **Workload-neutral contract.** The `meta/addons/` contract applies to any role type that declares role-level extensions, including desktop roles such as `desk-gnome-extensions`. The materialised path still uses the role's assembled application entry, `applications.<role_id>.addons`.
8. **First slice.** The first end-to-end migration is `web-app-friendica` (`ldapauth`, bridges `ldap` to `svc-db-openldap`), because it already exercises the bridge rule and the service-flag enablement path.
9. **External drift monitoring.** Addon freshness is checked by opt-in external tests under `tests/external/update/addons/`. These tests are warn-only, emit GitHub Actions warning annotations, and run through `make test-external`, which `make test` runs alongside the other suites, in the same way as Docker image and repository-ref external update checks.
10. **Update PR behaviour.** The scheduled update workflow MAY open or refresh an update pull request for addon version bumps and newly discovered catalog entries. Addon entries *discovered by update automation* MUST be added disabled by default (`enabled: false`) and MUST NOT silently enable new runtime behaviour. This hard-off default applies to auto-discovered addons only; it does NOT override the auto-enable-with-partner rule for deliberately-wired integrations (Decision 5).
11. **Every addon ships a Playwright test.** Each addon with a user-facing surface MUST add a matching Playwright spec under `roles/<role>/files/playwright/` that exercises that addon's behaviour (e.g. an `ldapauth`/`sociallogin` login path, a `wp-discourse` round-trip, an enabled Odoo module's UI entry point). Desktop roles (`desk-*`) drive no web surface a Playwright test could exercise and therefore NEVER ship addon specs — the lint forbids spec files under `desk-*` roles. For every web-facing role there is no per-addon exemption: an addon is considered migrated only once its Playwright spec is present and green. Cross-role integration specs (proving two roles are actually connected) run under a dedicated **integration-pair deploy variant** that co-deploys both partner roles, and are added incrementally as each ✅ pair is wired rather than all upfront.
12. **Addon state is a variant axis.** Optional addons (`required: false`) MUST express their enabled/disabled split through the role's [`meta/variants.yml`](../contributing/design/role/services/layout.md) so CI matrix runs exercise both states, mirroring requirement 050's MCP variant axis. Required addons (`required: true`) are not a variant axis because they are always installed.
13. **Network bridges are addons.** Appservice / network bridges (e.g. the Matrix `mautrix` bridges to WhatsApp, Telegram, Signal, Slack, Facebook, Instagram) are addons declared under `meta/addons/` with `mechanism: bridge`, one file per bridged network. Each bridge owns its credentials in [`meta/secrets.yml`](../contributing/design/role/services/layout.md) and is `required: false` and disabled by default. The role's former bridge declarations (e.g. `web-app-matrix`'s `vars/bridges.yml`) are absorbed into `meta/addons/`.
14. **The integration matrix is the cross-role addon backlog.** The role×role capability map is generated on every docs build by [infinito_docs/generators/integrations.py](../../roles/web-app-docs/files/python/infinito_docs/generators/integrations.py) and reached from [docs/architecture/integrations.rst](../architecture/integrations.rst); [027-integration-matrix.md](027-integration-matrix.md) states where an integration's truth lives and which ones are still open. **Wired** edges are integrations already active through an infinito-native service flag in the row role's `meta/services.yml` (e.g. `sso`→keycloak, `matomo`, `prometheus`, `email`→mailu), derived by scanning the repository, no action required. **Declared** edges are upstream app↔app plugins wired as addons. **Open** edges are verified upstream plugins that nothing declares yet, the backlog this requirement commits to wire. **Paid** edges are the same as open but gated behind a commercial tier (opt-in, operator-enabled). No committed copy of the map exists to drift, so there is nothing to regenerate by hand; the `meta/addons/` migrations move an edge from open to declared over time.
15. **Scope is the full backlog, executed in phases.** The definition of done is the FULL set: every ✅ cell in the matrix wired as an addon, and an exhaustive per-`web-app-*`-role upstream-plugin survey completed so the ✅ layer is exhaustive rather than hub-biased. Delivery is phased: the shared contract plus the first-slice roles land first (see [Implementation Strategy](#implementation-strategy)), then the remaining roles and ✅ wirings sweep incrementally, but no phase reduces scope. The requirement is not complete until the full ✅ set is wired and every `web-app-*` role surveyed.
16. **The integration matrix is a generated artifact with a sanctioned generator.** The generator is a [docs-build generator](../../roles/web-app-docs/files/python/infinito_docs/generators/integrations.py) that emits its pages on every docs build, so no copy is committed and none can drift. It MUST satisfy the repo lints: it stays under the 500-line limit, it uses the shared project-root helper instead of a local `__file__` upward walk, and it carries no self-path literal or `requirement NNN` token. It derives every edge from the repository, so a dead upstream URL cannot outlive the declaration it came from.
17. **Only bridging addons add a service block.** A `<target>:` service block is added to the row role ONLY for addons that declare a `bridges:` dependency (per Decision 3), i.e. the in-repo cross-role integrations; a plain addon with no cross-role dependency adds no service block. Each bridging addon's `<target>:` block carries the standard dynamic `enabled`/`shared` flags with matching true/false `meta/variants.yml` coverage, and (for web-facing pairs) a co-deploy Playwright spec. Across the in-repo ✅ set this is a bounded, mechanical expansion scoped to the bridging integrations, accepted as part of Decision 15's full scope.
18. **Numbering.** This document is `026-unified-addon-syntax.md`. It builds on [050-mcp-role-integration](050-mcp-role-integration.md), formerly numbered 025, and is continued by [027-integration-matrix](027-integration-matrix.md).

## Current State Audit

Each row was a migration target and now states what its `meta/addons/` declares after the migration. "Addons" counts the addon files, "Required" those with `required: true`, and "Bridged services" are the service keys their `bridges:` lists name, each resolving to a service block of the same role. [test_addons_audit.py](../../tests/lint/ansible/services/test_addons_audit.py) classifies every role under `roles/` and fails when a row no longer matches or a role with addons has no row.

| Role | App-native term (`mechanism`) | Addons | Required | Bridged services |
|---|---|---|---|---|
| [web-app-friendica](../../roles/web-app-friendica/) | `addon` | 1 | 0 | `ldap` |
| [web-app-odoo](../../roles/web-app-odoo/) | `module` | 10 | 7 | `email`, `nextcloud`, `sso` |
| [web-app-nextcloud](../../roles/web-app-nextcloud/) | `plugin` | 54 | 45 | `bigbluebutton`, `collabora`, `coturn`, `discourse`, `flowise`, `gitlab`, `ldap`, `litellm`, `mastodon`, `matrix`, `mattermost`, `moodle`, `onlyoffice`, `openproject`, `openwebui`, `peertube`, `sso`, `suitecrm`, `talk`, `xwiki`, `zammad` |
| [web-app-wordpress](../../roles/web-app-wordpress/) | `mu_plugin`, `plugin` | 20 | 12 | `bigbluebutton`, `design`, `discourse`, `listmonk`, `litellm`, `peertube`, `sso`, `translate` |
| [web-app-mediawiki](../../roles/web-app-mediawiki/) | `extension` | 8 | 3 | `discourse`, `litellm`, `peertube`, `seaweedfs`, `sso`, `translate` |
| [web-app-xwiki](../../roles/web-app-xwiki/) | `extension` | 3 | 0 | `ldap`, `litellm`, `sso` |
| [web-app-joomla](../../roles/web-app-joomla/) | `plugin` | 1 | 0 | `sso` |
| [web-app-drupal](../../roles/web-app-drupal/) | `module` | 3 | 2 | `sso` |
| [web-app-matrix](../../roles/web-app-matrix/) | `addon`, `bridge`, `module` | 12 | 0 | `gitlab`, `jira`, `jitsi`, `litellm`, `n8n`, `prometheus` |
| [web-app-discourse](../../roles/web-app-discourse/) | `plugin`, `theme` | 12 | 1 | `bigbluebutton`, `jitsi`, `ldap`, `litellm`, `mastodon`, `matrix`, `mattermost`, `prometheus`, `sso`, `translate` |
| [web-app-pretix](../../roles/web-app-pretix/) | `plugin` | 1 | 0 | `sso` |
| [web-app-mattermost](../../roles/web-app-mattermost/) | `addon`, `plugin` | 7 | 0 | `gitlab`, `jenkins`, `jira`, `jitsi`, `openwebui`, `prometheus`, `sso` |
| [dsk-chromium](../../roles/dsk-chromium/) | `extension` | 3 | 3 | none (desktop role) |
| [dsk-firefox](../../roles/dsk-firefox/) | `extension` | 2 | 2 | none (desktop role) |
| [dsk-gnome](../../roles/dsk-gnome/) | `extension` | 3 | 2 | none (desktop role) |
| [dsk-gnome-extensions](../../roles/dsk-gnome-extensions/) | none | 0 | 0 | none (desktop role) |

These roles were no migration target and gained their addons later through the [integration matrix](027-integration-matrix.md) wiring; the same test keeps their rows current.

| Role | App-native term (`mechanism`) | Addons | Required | Bridged services |
|---|---|---|---|---|
| [web-app-baserow](../../roles/web-app-baserow/) | `plugin` | 1 | 0 | `sso` |
| [web-app-bigbluebutton](../../roles/web-app-bigbluebutton/) | `module` | 1 | 0 | `sso` |
| [web-app-erpnext](../../roles/web-app-erpnext/) | `module` | 2 | 0 | `email`, `sso` |
| [web-app-espocrm](../../roles/web-app-espocrm/) | `extension` | 2 | 0 | `email`, `sso` |
| [web-app-gitlab](../../roles/web-app-gitlab/) | `plugin` | 6 | 0 | `confluence`, `jenkins`, `jira`, `matrix`, `mattermost`, `sso` |
| [web-app-jellyfin](../../roles/web-app-jellyfin/) | `plugin` | 2 | 0 | none |
| [web-app-jenkins](../../roles/web-app-jenkins/) | `plugin` | 5 | 5 | `gitea`, `gitlab`, `mattermost`, `prometheus`, `sso` |
| [web-app-matomo](../../roles/web-app-matomo/) | `plugin` | 1 | 0 | `sso` |
| [web-app-moodle](../../roles/web-app-moodle/) | `plugin` | 7 | 0 | `bigbluebutton`, `jitsi`, `matrix`, `nextcloud`, `openwebui`, `seaweedfs`, `sso` |
| [web-app-openbao](../../roles/web-app-openbao/) | `plugin` | 1 | 1 | `ldap` |
| [web-app-openproject](../../roles/web-app-openproject/) | `module` | 3 | 1 | `gitlab`, `nextcloud`, `sso` |
| [web-app-peertube](../../roles/web-app-peertube/) | `plugin` | 1 | 0 | `sso` |
| [web-app-suitecrm](../../roles/web-app-suitecrm/) | `module` | 2 | 0 | `email`, `sso` |
| [web-app-taiga](../../roles/web-app-taiga/) | `plugin` | 1 | 0 | `sso` |
| [web-app-zammad](../../roles/web-app-zammad/) | `bridge`, `module` | 2 | 0 | `email`, `sso` |
| [dsk-blender](../../roles/dsk-blender/) | `addon` | 2 | 0 | none (desktop role) |
| [dsk-code](../../roles/dsk-code/) | `extension` | 4 | 0 | none (desktop role) |

### Out of scope: database/runtime engine extensions

These roles declare an `extensions:` key that is **not** an application addon but a database/cache engine feature, provisioned at the storage layer. These MUST stay where they are and MUST NOT move into `meta/addons/`:

- [web-app-mobilizon](../../roles/web-app-mobilizon/): PostgreSQL extensions `postgis, pg_trgm, unaccent` ([meta/services.yml](../../roles/web-app-mobilizon/meta/services.yml)).
- [web-app-bookwyrm](../../roles/web-app-bookwyrm/): engine extension `bloom` ([meta/services.yml](../../roles/web-app-bookwyrm/meta/services.yml)).
- [web-app-discourse](../../roles/web-app-discourse/): PostgreSQL extension `vector` ([meta/services.yml](../../roles/web-app-discourse/meta/services.yml)), beside its plugin addons.
- [web-app-kix](../../roles/web-app-kix/): PostgreSQL extension `pg_trgm` ([meta/services.yml](../../roles/web-app-kix/meta/services.yml)).
- [web-svc-assistant](../../roles/web-svc-assistant/): PostgreSQL extension `vector` for its knowledge index ([meta/services.yml](../../roles/web-svc-assistant/meta/services.yml)).

The audit MUST classify these as `db-extension` (out of scope), so a later sweep does not mistake them for app addons. If a future role mixes app addons and DB extensions under one key, the migration MUST split them by destination.

A grep for `meta/addons/` before implementation MUST return nothing, and that baseline MUST be recorded in the implementing PR.

## Cross-Role Integration Matrix

The map of which role wires in which is derived from the roles themselves on every docs build, by [infinito_docs/generators/integrations.py](../../roles/web-app-docs/files/python/infinito_docs/generators/integrations.py), and reached from [docs/architecture/integrations.rst](../architecture/integrations.rst). Its two sources are the declarations this requirement governs: a **wired** edge comes from a top-level service key in the row role's `meta/services.yml`, and a **declared** edge from the `bridges:` entry of a `meta/addons/*.yml`. Edges are directional — the row hosts the flag or the plugin — so a bidirectional pair such as `nextcloud`↔`openproject` appears twice. It currently covers 98 roles with **811 wired edges plus 99 bridged addon edges**.

Both layers are exhaustive over what the repository declares, which is exactly why the backlog lives outside them: an **open** pair, where a verified upstream plugin exists but nothing declares it, has no generated representation at all. Moving a pair from open to declared is the per-role upstream survey, and that survey is itself an acceptance criterion of this requirement (a MediaWiki deep-dive, for instance, added `DiscourseSsoConsumer`, `PeerTubeEmbed`, `MachineTranslation`→libretranslate, `Extension:AWS`→minio and an LLM editor→openwebui). [027-integration-matrix.md](027-integration-matrix.md) states where each layer's truth lives and why no frozen copy of the map is kept.

## Target Schema

### Addon declaration: `meta/addons/<addon_id>.yml`

Every role that ships role-level extensions MUST declare them under `roles/<role>/meta/addons/`, one file per addon at `meta/addons/<addon_id>.yml`. The file root IS the addon spec; there is NO wrapping `<addon_id>:` key (the filename stem supplies the addon id).

```yaml
# roles/web-app-friendica/meta/addons/ldapauth.yml  (file root IS the addon spec)
enabled: "{{ lookup('config', application_id, 'services.ldap.enabled') | bool }}"
required: false             # true for core modules that must always install
mechanism: addon            # addon | plugin | mu_plugin | extension | module
source: upstream            # upstream | bundled | vendored | built
bridges:                    # optional; service keys declared in meta/services.yml
  - ldap
version: ""                 # optional upstream pin; "" means upstream default
group: optional             # optional grouping label (e.g. odoo core/optional)
update:
  monitored: true           # optional; external tests check latest versions
  catalog: friendica-addons # optional; supported upstream catalog adapter
  upstream_id: ldapauth     # optional; defaults to addon id
```

Field rules:

- `enabled` (optional) defaults to `false` when omitted, except when `required: true` is set. When the addon bridges exactly one service, `enabled` SHOULD reference that service's `enabled` flag rather than re-deriving group membership.
- `required` (optional) defaults to `false`. When `required: true`, the addon is part of the role's baseline install contract, is treated as enabled even when `enabled` is omitted, and MUST NOT set `enabled: false`. `required` also gates install-failure handling: a failed install of a `required: true` addon MUST hard-fail the play; a failed install of a `required: false` addon MUST emit a warning, skip the addon, and continue.
- `mechanism` (required) MUST be one of `addon`, `plugin`, `mu_plugin`, `extension`, `module`, `bridge`. It records the upstream installation mechanism and selects which task path installs the addon. `mechanism: bridge` denotes a network/appservice bridge addon (see Confirmed Decision 13) and is distinct from the `bridges:` field below.
- `source` (required) MUST be one of `upstream` (installed from the app's own registry), `bundled` (ships with the image), `vendored` (committed under `roles/<role>/files/`), or `built` (compiled/zipped during the play, e.g. the Joomla OIDC plugin).
- `bridges` (optional) MUST be a non-empty list when present. Each entry MUST name a service key that exists in the same role's `meta/services.yml`. Omit the key entirely when the addon has no cross-role dependency.
- `version` (optional) MUST be a string. `""` means "track the app's default". A concrete pin MUST be a string, never an unquoted number.
- `group` (optional) is a free label used by roles that partition addons (e.g. Odoo `core` vs `optional`). It MUST NOT affect enablement.
- `update` (optional) controls live upstream monitoring. `update.monitored` defaults to `false`; `update.catalog` MUST name a supported external-test catalog adapter; `update.upstream_id` defaults to `<addon_id>`.
- `config` (optional) is an opaque, role-interpreted mapping holding the addon's full runtime configuration payload (e.g. Nextcloud `occ config:app` key/value sets, OIDC provider blocks). Lint MUST NOT constrain its inner shape beyond requiring a mapping; only the owning role's tasks read it. Secrets inside `config` MUST resolve through `lookup('config', application_id, 'secrets.credentials.<name>')` and MUST NOT be inlined literally. Lint enforces this with a bounded heuristic: any `config` value whose key matches a secret-name pattern (`*secret*`, `*password*`, `*token*`, `*client_secret*`, `*api_key*`, case-insensitive) MUST be a `lookup(..., 'credentials.<name>')` expression; a bare literal under such a key fails lint.

#### Worked example: absorbing per-addon config

A Nextcloud plugin that previously lived as a standalone config file moves wholesale into its `config:` block:

```yaml
# roles/web-app-nextcloud/meta/addons/sociallogin.yml  (file root IS the addon spec)
enabled: "{{ lookup('config', application_id, 'services.sso.enabled') | bool }}"
mechanism: plugin
source: upstream
bridges:
  - sso
config:
  plugin_configuration:
    - appid: sociallogin
      configkey: custom_providers
      configvalue:
        custom_oidc:
          - name: "{{ lookup('domain','web-app-keycloak') }}"
            clientId: "{{ OIDC.CLIENT.ID }}"
            clientSecret: "{{ OIDC.CLIENT.SECRET }}"
            # ... remaining provider keys, verbatim from the former vars/plugins/sociallogin.yml ...
```

The former `roles/web-app-nextcloud/vars/plugins/sociallogin.yml` is deleted; the install/enable/configure tasks read `applications.web-app-nextcloud.addons.sociallogin.config` instead.

#### Worked example: network bridge addon

A Matrix mautrix bridge becomes one addon entry per bridged network, absorbing the former `vars/bridges.yml`:

```yaml
# roles/web-app-matrix/meta/addons/mautrix-telegram.yml  (file root IS the addon spec)
enabled: false
required: false
mechanism: bridge
source: upstream
config:
  bridge_name: telegram
  database_username: mautrix_telegram_bridge
  database_name: mautrix_telegram_bridge
  database_password: "{{ lookup('config', application_id, 'secrets.credentials.mautrix_telegram_bridge_database_password') }}"
```

The bridge's database password stays declared in [meta/secrets.yml](../../roles/web-app-matrix/meta/secrets.yml) `credentials:` and is referenced, never inlined. Each additional network (`whatsapp`, `signal`, `slack`, `facebook`, `instagram`) is its own `mechanism: bridge` addon.

### Install-failure handling

The install task path for every addon MUST honour the `required` field:

- A `required: true` addon whose install step fails MUST fail the play (no `failed_when: false` swallowing the error).
- A `required: false` addon whose install step fails MUST register the failure, emit a warning (role log line plus, in CI, a GitHub Actions warning annotation via `utils.annotations.message.warning`), skip the addon's remaining steps, and let the play continue.
- The warning MUST name the role, the addon id, and the failing step so the operator can act without reading raw task output.

### Bridge rule

The central rule of this requirement:

> For every addon entry with a non-empty `bridges:` list, each listed service key MUST be declared as a service block in the same role's `meta/services.yml`, following the established cross-role flag pattern.

Example: the `ldapauth` addon above requires that [web-app-friendica/meta/services.yml](../../roles/web-app-friendica/meta/services.yml) already declares:

```yaml
# roles/web-app-friendica/meta/services.yml  (excerpt)
ldap:
  enabled: "{{ 'svc-db-openldap' in group_names }}"
  shared:  "{{ 'svc-db-openldap' in group_names }}"
```

Rules:

- An addon MUST NOT bridge a service that is absent from `meta/services.yml`; lint fails with the missing key named.
- A bridged service block MUST carry the standard `enabled` / `shared` flags so requirement 019 (services.yml parity) and the SSO/LDAP coverage requirements (017, 018) continue to apply unchanged.
- The bridge declaration is one-directional metadata (this role depends on that service). It MUST NOT be used to auto-enable the other role; enablement stays driven by group membership and the existing `run_after` ordering.
- If a role uses another service around the application but the addon does not talk to that service directly, the service MUST stay in `meta/services.yml` and MUST NOT be listed in the addon's `bridges:`. Friendica's oauth2-proxy-backed `sso` service is such a front-door auth gate for `ldapauth`.

### Materialised path and loader

- `meta/addons/<addon_id>.yml.<...>` materialises at `applications.<role_id>.addons.<addon_id>.<...>`, consistent with the file-root convention in [layout.md](../contributing/design/role/services/layout.md).
- The existing application loader (`utils/cache/applications.py`) MUST load every `meta/addons/*.yml` like the other file-rooted meta topics. No new generated repository-wide dictionary is introduced.
- The `addons` key MUST be removed from the "inlined under the primary entity" set in [layout.md](../contributing/design/role/services/layout.md) and documented as its own topic file.

### Per-addon task hooks

- An addon that needs install/enable/configure logic beyond the generic `config:` payload MUST place it in `roles/<role>/tasks/addons/<addon_id>.yml`, mirroring the `meta/addons/<addon_id>.yml` file-root convention.
- The role's addon-processing loop MUST include `tasks/addons/<addon_id>.yml` when present and tolerate its absence.
- Existing per-plugin task logic MUST be moved under `tasks/addons/` so the schema is uniform across roles (superseding ad-hoc locations such as the former per-plugin hook directories).

### Proprietary API credentials (the `API` SPOT)

- Credentials for proprietary / external (non-self-hosted) providers MUST be declared once in `group_vars/all/18_api.yml` under `API_DECLARATIONS` (a key per provider, e.g. `cloudflare`, `telegram`, `github`, `google`, `jira`), defaulting to empty. Vault-backed inventory values belong under `API`; the API lookup merges them over the declarations.
- All access to those values MUST go through the `lookup('api', '<provider>.<key>')` plugin ([plugins/lookup/api.py](../../plugins/lookup/api.py)), giving the proprietary-API logic a single point to change.
- An integration whose partner is self-hostable in-repo (e.g. `gitlab`) is wired as a local `bridges:` integration gated on the partner role being present. An integration whose target is purely proprietary / external (e.g. `github`, `google`, Atlassian Cloud) carries NO `bridges:` and MUST be enabled only when its `lookup('api', '<provider>.client_id')` and `client_secret` are present.
- `jira` names two different things and the rule splits along that line. The in-repo role `web-app-jira` is a self-hostable partner, so `roles/web-app-gitlab/meta/addons/jira.yml`, `roles/web-app-matrix/meta/addons/hookshot-jira.yml` and `roles/web-app-mattermost/meta/addons/mattermost-plugin-jira.yml` declare `bridges: [jira]`; the role is `lifecycle: eol`, so those three stay dormant behind a literal `false` rather than being removed, which the `eol-dependency` rule enforces. Atlassian Cloud is the proprietary target, reached by `roles/web-app-nextcloud/meta/addons/integration_jira.yml` through `lookup('api_enabled', 'jira')` with no `bridges:` at all.

### Per-addon Playwright specs

- Every addon of a web-facing role MUST ship `roles/<role>/files/playwright/addons/<addon_id>.spec.js`. There is NO per-addon exemption: no mechanism-based auto-exempt and no `# nocheck` escape; network bridges and auth extensions covered by the role's OIDC/LDAP login spec all ship their own spec asserting the addon-specific behaviour or skip-on-disabled gating. Desktop (`desk-*`) roles are the one exception — they drive no web surface, so they MUST NOT ship addon specs and the lint forbids them.
- Each addon spec MUST guard on the addon being enabled via `skipUnlessAddonEnabled('<addon_id>')`, backed by the `ADDON_<ID>_ENABLED` flags rendered into `templates/playwright.env.j2`, and skip cleanly when it is not.
- The `test-e2e-playwright` role MUST stage `files/playwright/` recursively (so `addons/` is included) and discover specs recursively.

### External update monitoring

Addon monitoring MUST follow the existing external-update pattern used for Docker image versions and repository refs.

Rules:

- Live upstream checks MUST live under `tests/external/update/addons/` and run through `make test-external`, which the default `make test` flow runs, staying warn-only there.
- The external addon test MUST emit warnings, not failures, when a monitored addon has a newer upstream version.
- The external addon test MUST emit warnings, not failures, when a supported catalog adapter detects a new relevant addon that is not listed in `meta/addons/`.
- Catalog discovery MUST be bounded by explicit adapters and curated relevance rules. The test MUST NOT warn for every package in broad public marketplaces such as the full WordPress plugin directory.
- New addon suggestions MUST include enough data for review: role id, addon id, upstream id, mechanism, source, catalog URL, and why the addon is considered relevant.
- Version suggestions MUST include the current pinned version, latest upstream version, source file, and line number where possible.
- The scheduled update workflow MUST be able to reuse the same discovery logic in update mode. Version bumps MAY update `version`; new addon entries MAY be added with `enabled: false`, `required: false`, and complete `update` metadata.
- Update automation MUST preserve existing `enabled`, `required`, `bridges`, and credential-related fields, and MUST NOT enable newly discovered addons automatically.

## Acceptance Criteria

### Repository-wide audit

- [x] A deterministic audit command or test enumerates every role under `roles/` and classifies addon support by `mechanism` (`addon`, `plugin`, `mu_plugin`, `extension`, `module`, `bridge`), `db-extension` (out of scope), or `none`. ([test_addons_audit.py](../../tests/lint/ansible/services/test_addons_audit.py) `audit()` walks every role directory; Discourse also ships a `theme` mechanism and is both addon-bearing and `db-extension`.)
- [x] The audit reproduces every row of the [Current State Audit](#current-state-audit), including the `bridge`-mechanism (`web-app-matrix`), the newly surveyed `plugin`/`extension` roles (`web-app-discourse`, `web-app-pretix`, `web-app-mattermost`, `dsk-chromium`, `dsk-firefox`, `dsk-gnome`), and the out-of-scope `db-extension` roles (`web-app-mobilizon`, `web-app-bookwyrm`, `web-app-discourse`, `web-app-kix`), and records, per role, the addon ids, their `mechanism`, their `required` state, and their `bridges`. (`table_problems()` fails on a stale row, a row for a missing role, an addon-bearing role without a row, and an out-of-scope list that differs from the `db-extension` roles; the fixture test proves each.)
- [ ] A grep for `meta/addons/` before implementation is recorded in the implementing PR to show the baseline was empty.

### Shared contract

- [x] [layout.md](../contributing/design/role/services/layout.md) documents `meta/addons/`: file-root convention, the addon schema, field defaults, allowed values, and the materialised path; and removes `addons` from the inlined-key list.
- [x] The application loader reads `meta/addons/` for every role and exposes `applications.<role_id>.addons.<addon_id>` through `lookup('config', application_id, 'addons.<addon_id>')`.
- [x] Role-meta lint under [`tests/lint/ansible/services/`](../../tests/lint/ansible/services/) rejects an invalid `mechanism` (outside the `addon`/`plugin`/`mu_plugin`/`extension`/`module`/`bridge` set), an invalid `source`, an invalid `update.catalog`, an empty `bridges: []`, a non-string `version`, a non-boolean `required`, `required: true` combined with `enabled: false`, a non-mapping `config`, a literal secret inlined in `config`, and missing required fields, honouring the `# nocheck:` suppression convention.
- [x] After the Nextcloud migration, no `roles/web-app-nextcloud/vars/plugins/*.yml` plugin-config file remains; a test asserts the directory's former per-plugin payloads now live under `applications.web-app-nextcloud.addons.<id>.config`. (`tests/unit/python/roles/web-app-nextcloud/test_plugin_config_absorbed.py` loads the application defaults and checks the eight payloads `b2fddf70a6` deleted: `bbb`, `onlyoffice`, `richdocuments`, `sociallogin`, `spreed`, `user_ldap`, `whiteboard`, `xwiki`.)

### Bridge contract

- [x] Lint fails when an addon's `bridges:` entry names a service key absent from the same role's `meta/services.yml`, and the error message names the role, addon id, and missing service key.
- [x] Lint verifies that every bridged service block carries `enabled` and `shared` flags.
- [x] A bridged addon's `enabled` value referencing its single bridged service's `enabled` flag passes lint without a duplicated group-membership expression.
- [x] Lint allows role-level service dependencies that are not addon bridges, such as Friendica's `sso` front-door auth gate, to remain in `meta/services.yml` without appearing under an unrelated addon's `bridges:`.

### Per-role migration

- [ ] [web-app-friendica](../../roles/web-app-friendica/) declares `ldapauth` in `meta/addons/` with `bridges: [ldap]`; the `ldap` and `sso` service blocks remain in `meta/services.yml`; [tasks/03_addons.yml](../../roles/web-app-friendica/tasks/03_addons.yml) reads the addon list from the new path; deploy behaviour is unchanged.
- [x] [web-app-odoo](../../roles/web-app-odoo/) declares its `core` and `optional` modules in `meta/addons/` using `mechanism: module`, `required: true` for core modules, and the `group` label; the install path reads the new path.
- [x] [web-app-nextcloud](../../roles/web-app-nextcloud/) declares each plugin in `meta/addons/`; `sociallogin` bridges `sso` and `user_ldap` bridges `ldap`, both present in `meta/services.yml`; each plugin's full runtime config from `vars/plugins/` is absorbed into its addon `config:` block and the superseded `vars/plugins/*.yml` files are deleted; the install/enable/configure tasks read the addon `config:` payload; deploy behaviour is unchanged.
- [x] [web-app-wordpress](../../roles/web-app-wordpress/) declares its `plugin` and `mu_plugin` entries in `meta/addons/`; the OIDC plugin bridges `sso` and `wp-discourse` bridges the Discourse service.
- [x] [web-app-mediawiki](../../roles/web-app-mediawiki/) declares `PluggableAuth` and `OpenIDConnect` in `meta/addons/` with `mechanism: extension`; `OpenIDConnect` bridges `sso`.
- [x] [web-app-xwiki](../../roles/web-app-xwiki/) declares its three plugins in `meta/addons/`, preserving `version` pins; bridges `sso`, `ldap`, and `litellm` resolve to service blocks.
- [x] [web-app-joomla](../../roles/web-app-joomla/) declares `plg_system_keycloak` in `meta/addons/` with `mechanism: plugin`, `source: built`, and `bridges: [sso]`.
- [x] [web-app-matrix](../../roles/web-app-matrix/) declares each mautrix network bridge in `meta/addons/` with `mechanism: bridge`, `required: false`, `enabled: false` by default, and its DB credential referenced from `meta/secrets.yml`; `vars/bridges.yml` is absorbed and deleted.
- [x] [web-app-discourse](../../roles/web-app-discourse/) declares its plugins in `meta/addons/` with `mechanism: plugin`; `discourse-ldap-auth` carries `bridges: [ldap]` resolving to the `ldap` service block, while `docker_manager`, `discourse-activity-pub`, and `discourse-akismet` carry no `bridges`.
- [x] [web-app-pretix](../../roles/web-app-pretix/) declares its `oidc` plugin in `meta/addons/` with `mechanism: plugin`, the `2.3.1` pin preserved as a string `version`, and `bridges: [sso]`.
- [x] [web-app-mattermost](../../roles/web-app-mattermost/) declares its plugins in `meta/addons/` with `mechanism: plugin`; the plugin volumes remain in `meta/volumes.yml`.
- [x] [dsk-chromium](../../roles/dsk-chromium/) and [dsk-firefox](../../roles/dsk-firefox/) declare their browser extensions in `meta/addons/` with `mechanism: extension`, no `bridges`, and ship NO Playwright specs (desktop roles have no web surface; the lint forbids specs under `dsk-*`).
- [x] [dsk-gnome](../../roles/dsk-gnome/) declares its gnome-shell extensions in `meta/addons/` with `mechanism: extension` and no `bridges`.
- [x] [dsk-gnome-extensions](../../roles/dsk-gnome-extensions/) declares its extensions in `meta/addons/` with `mechanism: extension` and no `bridges`. (Vacuously true: the role ships the extension manager with `plugins: []` in [meta/services.yml](../../roles/dsk-gnome-extensions/meta/services.yml), so it has no extension to declare; the concrete gnome-shell extensions live in the `meta/addons/` of [dsk-gnome](../../roles/dsk-gnome/). The audit classifies it `none`.)
- [x] [web-app-mobilizon](../../roles/web-app-mobilizon/) and [web-app-bookwyrm](../../roles/web-app-bookwyrm/) keep their `extensions:` (PostgreSQL/engine extensions) in `meta/services.yml`; they are classified `db-extension` and explicitly NOT migrated to `meta/addons/`.

### Cross-role integration (matrix backlog)

- [x] The matrix is emitted by [infinito_docs/generators/integrations.py](../../roles/web-app-docs/files/python/infinito_docs/generators/integrations.py) on every docs build, so no copy is committed and none can drift. The generator derives ☑️ edges by scanning every role's `meta/services.yml` keys and ✅ edges from every `meta/addons/*.yml` `bridges:` list.
- [x] The matrix axes list the role id of **every** `web-app-*` and `web-svc-*` role the generator finds under `roles/`; a role added later appears in the next generated matrix.
- [ ] ☑️ cells (infinito-native service flags already declared in `meta/services.yml`) are NOT re-declared as `meta/addons/` addons; they remain service integrations, and only ✅/🪙 cells become new addons.
- The matrix and survey backlog (the per-role upstream-plugin survey, wiring every open cell, gating integration addons on their partner, opt-in paid cells, reconciling already-wired plugins, the cross-role integration specs and the SSO cells) moved to the acceptance criteria of [027](027-integration-matrix.md).

### External drift and update PRs

- [x] `tests/external/update/addons/` contains a warn-only external test that checks every addon with `update.monitored=true` for newer upstream versions. (`tests/external/update/addons/test_addon_versions.py::test_monitored_addon_pins_are_current` resolves every addon pin through `utils/update/source.py` `addon_entries` and `outdated` and warns per outdated pin; a monitored addon without a pin tracks the application's default. `tests/lint/repository/test_version_pins_are_watched.py` keeps every pinned addon resolvable, so no monitored pin escapes the check. `tests/external/update/source/test_version_sources.py` reads `service_entries` only, so no addon is checked twice; `tests/unit/python/utils/update/test_source.py::TestEntriesSplitByOwner` pins the split.)
- [ ] The external addon test emits GitHub Actions warning annotations for outdated addon versions and for relevant new catalog entries that are not listed in `meta/addons/`.
- [x] The external addon test is runnable through `make test-external`, which the default `make test` flow runs, and stays warn-only inside it.
- [x] The supported catalog adapters are documented and bounded so broad marketplaces do not produce unreviewable warning noise.
- [ ] The scheduled update workflow opens or refreshes an update pull request when addon versions can be bumped or when relevant new addon entries can be added.
- [ ] Update automation adds newly discovered addons with `enabled: false`, `required: false`, complete `update` metadata, and no credentials.
- [x] Update automation preserves existing enablement, bridge, required, and credential-related fields when bumping addon versions.

### Tests

- [x] Unit or integration tests validate the addon schema and reject unsafe or malformed entries.
- [x] A parity test (in the spirit of requirement 019) asserts that every addon `bridges:` key has a matching `meta/services.yml` block, repo-wide.
- [x] A schema test verifies that `enabled` may be omitted, defaults to `false` for optional addons, defaults to true for `required: true`, and rejects `required: true` with `enabled: false`.
- [ ] An install-failure test proves that a failing `required: true` addon hard-fails the play, while a failing `required: false` addon emits a warning, is skipped, and the play continues.
- [ ] Each role with optional (`required: false`) addons expresses the enabled/disabled split as a `meta/variants.yml` axis so the CI matrix exercises both states (mirroring requirement 050).
- [x] Unit tests cover the external addon discovery logic with fixture catalogs for a version bump, a newly discovered addon, and a marketplace entry intentionally ignored by the curated relevance rules.
- [ ] Each migrated role's existing deploy path stays green; no addon behaviour regresses.
- LDAP- and SSO-bridging addons remain covered by the existing Playwright LDAP/SSO requirements (017/018) without new per-role wiring. Superseded by the per-addon spec rule below: every addon of a web-facing role ships its own `files/playwright/addons/<id>.spec.js`, guarded by `skipUnlessAddonEnabled`.
- [ ] Every addon of a web-facing role ships a matching Playwright spec under `roles/<role>/files/playwright/addons/` covering that addon's behaviour, and that spec is green before the addon is marked migrated. Desktop (`desk-*`) roles ship NO specs (the lint forbids them).

### Per-addon tasks, specs, and the API SPOT

- [x] A lint (`tests/lint/ansible/services/test_addons_playwright_spec.py`) requires, for every addon of a web-facing role, a `roles/<role>/files/playwright/addons/<id>.spec.js` (no mechanism-based auto-exempt and no `# nocheck` escape) and forbids specs under desktop `desk-*` roles; it passes repo-wide.
- [x] The `test-e2e-playwright` role stages `files/playwright/` recursively and discovers specs recursively, so `files/playwright/addons/*.spec.js` are staged and run.
- [x] Each addon spec guards on the addon being enabled (`skipUnlessAddonEnabled`) via the `ADDON_<ID>_ENABLED` flags rendered into `templates/playwright.env.j2`.
- [x] Per-addon task hooks live in `roles/<role>/tasks/addons/<id>.yml`; the former per-plugin task logic was moved there for a uniform schema.
- [x] Proprietary / external API credentials are declared once in `group_vars/all/18_api.yml` (`API_DECLARATIONS` mapping), overridden through the inventory's `API` mapping, and accessed exclusively through the `lookup('api', '<provider>.<key>')` plugin; the existing cloudflare/telegram code routes through it.
- [x] Self-hostable integration partners (e.g. `gitlab`, and the EOL `jira`, whose three bridged addons stay dormant behind a literal `false`) are wired as local `bridges:` integrations; purely proprietary targets (`github`, `google`, Atlassian Cloud via `integration_jira`) carry no `bridges:` and are enabled only when their `API` credentials are present.
- [ ] Each cross-role integration spec drives the full OAuth connect-flow and is green when both the host and partner roles are deployed (deploy-gated; skips cleanly when the integration is not provisioned).

### Documentation

- [x] [layout.md](../contributing/design/role/services/layout.md) and the [plugins README](../../plugins/README.md) cross-reference each other so the Ansible-`plugins/` concept and the application-`addons` concept are not conflated.
- [x] Each migrated role README documents its addons, their `mechanism`, default state, and which services they bridge.
- [ ] This requirement file is cross-linked from the implementing PR.

## Validation Apps

The implementation MUST validate the bridge rule and the loader on the first slice before sweeping the rest:

```bash
INFINITO_APPS="web-app-friendica" \
  make deploy-fresh-purged-apps INFINITO_FULL_CYCLE=true
```

After the first slice is green, each migrated role MUST pass its role-local deploy path and any matrix variants affected by the migration.

## Prerequisites

Before starting implementation work, the agent MUST read [AGENTS.md](../../AGENTS.md) and follow all instructions in it.

## Implementation Strategy

1. Add the `meta/addons/` schema and loader support, the `tests/lint/ansible/services/` lint rules (schema + bridge resolution), and the [layout.md](../contributing/design/role/services/layout.md) documentation.
2. Add the repo-wide bridge-parity test.
3. Add the external addon update checker, its fixture-backed unit tests, and update-workflow integration for warn-only drift detection and update pull requests.
4. Migrate `web-app-friendica` as the first end-to-end slice (addon list + bridge resolution + task rewire) and prove deploy parity.
5. Sweep the remaining roles one at a time: odoo, nextcloud, wordpress, mediawiki, xwiki, joomla, matrix (bridges), discourse, pretix, mattermost, desk-chromium, desk-firefox, desk-gnome, and desk-gnome-extensions. Keep each role's README, variants, and tests aligned. Leave the out-of-scope `db-extension` roles (mobilizon, bookwyrm) untouched.
6. Remove `addons` from the inlined-key set once every role is migrated.

## Commit Policy

- The shared schema, loader, lint, and the first migrated role MAY land together.
- Each additional role SHOULD land in a focused commit or PR when it can be validated independently.
- The implementing PR MUST NOT mark any Acceptance Criterion complete until the behavior is verified end to end.
