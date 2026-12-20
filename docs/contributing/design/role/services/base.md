# Service Management 🧱

This page describes how shared services are declared, discovered, ordered, loaded, and injected.

## What Is a Service? 🧩

A service is a reusable dependency that an application enables via `services.<service_key>`.

Examples:

- `web-svc-cdn` provides the primary service key `cdn`
- `web-app-keycloak` provides `oidc`
- `svc-db-mariadb` provides `mariadb`

Each service entry lives in the provider role's own `meta/services.yml`, where the file root IS the services map keyed by `<entity_name>` (no `compose:` and no `services:` wrapper).
See [layout.md](layout.md) for the full per-role meta layout.

## Role-Local Service Metadata 🏷️

Service providers are self-describing.
The provider role owns:

- `enabled`
- `shared`
- optional `provides`
- optional `canonical`

Example (file root of `meta/services.yml`):

```yaml
keycloak:
  enabled: false
  shared: true
  provides: oidc
```

Canonical aliases are also role-local:

```yaml
cdn:
  enabled: false
  shared: true
css:
  enabled: true
  shared: true
  canonical: cdn
javascript:
  enabled: true
  shared: true
  canonical: cdn
```

Rules:

- The primary service entry is the role entity name returned by `entity_name`.
- `provides:` is only used when the public service name differs from the entity name.
- `canonical:` is only used on alias entries that resolve back to the primary service key.
- `frontend` vs. `backend` is derived from the role name prefix, not stored in config.

## Dashboard Card Target 🃏

A consumer's `dashboard` binding MAY name `card: <key>` to point its dashboard card, its Apps menu entry and its tile-reachability target at a domain other than the primary one:

```yaml
dashboard:
  bond: 1
  enabled: "{{ 'web-app-dashboard' in group_names }}"
  shared: "{{ 'web-app-dashboard' in group_names }}"
  card: element
```

Rules:

- `card:` MUST be a key of the role's `canonical` mapping in `meta/domains.yml`; the card URL is `lookup('canonical_url', <role>, <key>)`.
- Without `card:` the card targets the primary domain via `lookup('tls', <role>, 'url.base')`.

## Dashboard Card Display 👀

`enabled: false` on a consumer's `dashboard` binding takes the role out of the dashboard: no card, no Apps menu entry, no tile-reachability target and no dashboard origin in its CSP `frame-ancestors`.
The flag is read from the merged applications, so an inventory MAY set it per host without touching the role:

```yaml
applications:
  web-app-gitea:
    services:
      dashboard:
        enabled: false
```

Rules:

- `enabled:` MUST render to a boolean; any other value fails the card lookup.
- A `web-app-*` role without a `dashboard` binding still gets a card.

## Service Discovery 🔍

Service discovery is built from role configs, not from a central registry file.

Primary implementation files:

- [service_registry.py](../../../../../utils/roles/applications/services/registry.py)
- [service_registry.py lookup plugin](../../../../../plugins/lookup/service_registry.py)

The discovery layer:

- scans role configs from [roles/](../../../../../roles/)
- discovers provider entries from `services`
- derives deploy type and loader bucket from the role name
- resolves `provides:` and `canonical:`
- validates and applies `run_after:` from `meta/services.yml.<primary_entity>`

## Load Order 🧮

[main.yml](../../../../../roles/sys-service-loader/tasks/main.yml) is the single loader entry point for all shared services.

It runs from [01_constructor.yml](../../../../../tasks/stages/01_constructor.yml) before the normal application stage.

Global bucket order:

1. `universal`
2. `workstation`
3. `server`
4. `web-svc`
5. `web-app`

Within the same bucket, ordering is refined by `run_after:` declared on the provider role's primary entity in `meta/services.yml` (i.e. `services.<primary_entity>.run_after`).

Rules:

- `run_after:` entries are role names, not service keys.
- Cross-type `run_after:` is invalid and fails hard.
- Later-bucket dependencies are invalid and fail hard.
- Cross-type service dependencies do not need `run_after:` because constructor-stage loading already brings backend services up before normal app deployment.

## Loading vs Injection 🔀

Service loading and frontend injection are separate mechanisms.

### Loading 📥

Loading decides whether the provider role is deployed at all.

[main.yml](../../../../../roles/sys-service-loader/tasks/main.yml):

- queries the ordered discovered service list
- narrows it to the services at least one host of the play batch preloads, so no include is created only to be skipped
- checks `lookup('service', service_key).required`
- skips roles already protected by `run_once_*`
- loads services through [load/app.yml](../../../../../tasks/utils/load/app.yml)

Frontend service probe/load helper:

- [load_service.yml](../../../../../roles/sys-service-loader/tasks/load_service.yml)

### Injection 🔌

Injection decides whether a deployed app gets extra nginx integration such as dashboard, logout, CSS, or JavaScript hooks.

This stays in:

- [main.yml](../../../../../roles/sys-front-inj-all/tasks/main.yml)
- [inj_enabled.py](../../../../../roles/sys-front-inj-all/filter_plugins/inj_enabled.py)

Injection still reads the current app's `services.<feature>.enabled` flags.
It does not load provider roles.

## Lookup Plugins 🔎

### `service` 🧷

File: [service.py](../../../../../plugins/lookup/service.py)

Examples:

```yaml
lookup('service', 'matomo')
lookup('service', 'sso')
lookup('service', 'web-svc-cdn')
```

Returns:

- `id`
- `role`
- `enabled`
- `shared`
- `required` is True when some deployed app has the service with both `enabled: true` AND `shared: true`, directly or transitively through its own enabled service dependencies. This is the flag consumers should gate on when deciding whether to load, integrate with, or configure the service. A plain `enabled` flag is not enough on its own, because a service that is enabled but never shared with another app is not actually contractually required by anyone.

Behavior:

- accepts either a service key or a provider role name
- resolves aliases through `canonical`
- resolves provider roles through discovered primary service keys
- computes `required` transitively from enabled shared services

### `service_registry` 📚

File: [service_registry.py](../../../../../plugins/lookup/service_registry.py)

Examples:

```yaml
query('service_registry') | first
query('service_registry', 'ordered') | first
```

Modes:

- default: full discovered registry mapping
- `ordered`: ordered primary service entries for the service loader

### `applications_current_play` 🧭

File: [applications_current_play.py](../../../../../plugins/lookup/applications_current_play.py)

Builds the current-play application set including:

- group-selected roles
- transitive shared service dependencies
- meta dependencies

## Optional System Services 🎛️

The `svc-ctl-*` roles are host control services: health checks, alarms, cleanups, repairs and maintenance timers. Each one is optional per host.

- **Host opt-in:** a host runs a `svc-ctl-*` role only while it is a member of the inventory group named after the role. Leaving the host out of the group switches the service off for that host. Every entry point of such a role is gated by `lookup('service', '<role>').required`.
- **Migration:** inventories provisioned before `17.1.0` get the groups through the inventory migration `optional-system-services` ([optional_system_services.py](../../../../../cli/administration/inventory/migrations/optional_system_services.py)). It runs once per inventory and records itself under `_INFINITO_MIGRATIONS` in `host_vars`; a group the operator removes afterwards stays removed.
- **Per-app override:** only the keys in `PER_APP_SERVICE_KEYS` of [opt_out.py](../../../../../utils/roles/applications/services/opt_out.py) can be switched off for a single application: `alm_compose`, `cln_apps`, `hlth_container`, `hlth_csp`, `hlth_webserver`, `mtn_rbac_sync`, `rpr_container_soft`. An application that declares the key itself without `enabled` and `shared` both true drops out of the provider's lists: its domains, containers, compose projects, garbage collector manifest, RBAC hook or `OnFailure` alarm. The `service_opt_outs` filter returns those applications. The nearest declaring role decides for its own key; the host keeps the service for every other application.
- **Host-only keys:** every other key a `svc-ctl-*` role provides is switched off through the host inventory only. [test_optional_system_services.py](../../../../../tests/lint/ansible/roles/test_optional_system_services.py) rejects a literal `enabled: false` on such a key in a role's `meta/services.yml` or in a variant of its `meta/variants.yml`.
- **Callers fail loudly:** a role that needs a system service the host switched off MUST assert it and fail with a message naming the group, instead of silently running without it. [register.yml](../../../../../tasks/utils/rbac/sync/register.yml) does this for `svc-ctl-mtn-rbac-sync`, [require.yml](../../../../../roles/svc-ctl-mtn-cert-renew/tasks/utils/require.yml) for `svc-ctl-mtn-cert-renew` in Let's Encrypt mode.

## Database Services 🗄️

Relational databases are regular services:

- `svc-db-mariadb` provides `mariadb`
- `svc-db-postgres` provides `postgres`

Applications express database choice directly via the file root of `meta/services.yml`:

```yaml
mariadb:
  enabled: true
  shared: true
```

or:

```yaml
postgres:
  enabled: true
  shared: false
```

The `lookup('database', ...)` API is the convenience accessor for database connection values; it resolves the active direct database service from the role-local keys above.

## Related Files 📁

| File | Purpose |
|---|---|
| [service_registry.py](../../../../../utils/roles/applications/services/registry.py) | Service discovery, `provides`, `canonical`, bucket detection, `run_after` ordering |
| [service_registry.py lookup](../../../../../plugins/lookup/service_registry.py) | Exposes the discovered registry and ordered provider list to Ansible |
| [service.py](../../../../../plugins/lookup/service.py) | Resolves service flags and transitive need |
| [applications_current_play.py](../../../../../plugins/lookup/applications_current_play.py) | Builds the current play app graph with shared service deps |
| [main.yml](../../../../../roles/sys-service-loader/tasks/main.yml) | Single shared-service loader entry point |
| [load_service.yml](../../../../../roles/sys-service-loader/tasks/load_service.yml) | Per-service load helper used by the central service loader |
| [01_constructor.yml](../../../../../tasks/stages/01_constructor.yml) | Calls the service loader during constructor |
| [load/app.yml](../../../../../tasks/utils/load/app.yml) | Run-once role loader |
| [test_service_registry.py](../../../../../tests/unit/python/utils/roles/applications/services/test_registry.py) | Unit tests for discovery, buckets, and `run_after` ordering |
| [test_service.py](../../../../../tests/unit/python/plugins/lookup/test_service.py) | Unit tests for `lookup('service', ...)` |
| [test_resolvable.py](../../../../../tests/integration/infrastructure/services/test_resolvable.py) | Integration checks for discovered service resolution |
| [test_canonical.py](../../../../../tests/integration/infrastructure/services/test_canonical.py) | Canonical alias consistency checks |
| [test_transitive_dependencies.py](../../../../../tests/integration/infrastructure/services/test_transitive_dependencies.py) | Integration coverage for transitive dependency resolution |
