# Cache Helpers 💾

This package contains the in-process cache layers Infinito.Nexus uses to keep CLI tools, lookup plugins, and Ansible filters fast without re-reading or re-merging the same data multiple times per Python process.

## Modules 🧭

| Module | Caches |
|---|---|
| [yaml.py](yaml.py) | A single YAML file's parsed root, keyed by absolute path. Every other module routes its YAML reads through here so each file is parsed at most once per process. |
| [parsed.py](parsed.py) | In tests only: a folder through which the processes of one run share the parsed YAML files of the checkout. `yaml.py` asks it before it parses. The pytest plugin [parsed_yaml.py](../tests/pytest/parsed_yaml.py) creates the folder with mode `0700` and removes it. |
| [files.py](files.py) | The project tree's full path list (one walk per process) and per-file UTF-8 contents (`read_text`). Used by lint/integration tests and CLI tools that scan the repo. |
| [base.py](base.py) | Cross-cutting helpers: filesystem constants (`PROJECT_ROOT`, `ROLES_DIR`, `DEFAULT_TOKENS_FILE`), `_deep_merge`, cache-key + content-fingerprint signatures, the cross-domain re-entry guard, and the templar-render machinery. The only ansible-coupled symbol is `_render_with_templar`, which lazy-imports its dependency. |
| [applications.py](applications.py) | Per-app defaults + `get_merged_applications`; re-exports the variant getters. **Strictly ansible-free at import time** so the GitHub Actions runner-host CLI path (`cli.administration.deploy.development.init` → `plan_dev_inventory_matrix` → `get_variants`) keeps working without ansible installed. |
| [variants.py](variants.py) | `get_variants`, `with_variants`, `get_variant_overrides_only`: each role's `meta/variants.yml` merged onto its base config. Ansible-free at import time like `applications.py`. |
| [role/config.py](role/config.py) | `_build_role_base_config`: one role's `applications.<app>` payload from its `meta/` tree, and the canonical `meta/volumes.yml` kept out of it. |
| [role/defaults.py](role/defaults.py) | In tests only: the role defaults one play built, read by the next play through the folder of [parsed.py](parsed.py) as long as no file they come from has changed. |
| [forks.py](forks.py) | The unnamed file through which a forked worker hands the application or user defaults it built to its parent, and so to every later worker. |
| [carrier.py](carrier.py) | The play-scoped carriers of the rendered applications and users payloads: the non-persistent variable names `_INFINITO_APPLICATIONS_RENDERED` and `_INFINITO_USERS_RENDERED`, `merged_applications_cache_key`, `merged_users_cache_key`, and the readers `get_merged_applications` and `get_merged_users` consult before they render. |
| [tokens.py](tokens.py) | The token store the users are hydrated from: `resolve_tokens_file`, `load_store_users`, the `sys_token_store_users` fact and the digest the users cache and users carrier keys share (`store_signature`). |
| `users/` | User definitions, token store hydration, alias materialization, `get_user_defaults`, `get_merged_users`, `get_lazy_users` (package; `users/placeholders.py` substitutes `DOMAIN_PRIMARY` / `ORGANIZATION` / `SOFTWARE_NAME` ahead of the templar render pass). |
| [domains.py](domains.py) | Canonical-domains map derived from the merged applications view: `get_merged_domains`. A read issued while the applications render is in progress (the re-entry guard is set) sees the unrendered view, so it is cached under its own key and never answers a later read. |
| [evict.py](evict.py) | Nothing in process: the on-disk cache bounds behind `make cache-evict` and `make cache-status`, which measure each local cache, check the disk floor, sweep the shared folders and the models and evict the Nexus blob store. See [cache.md](../../docs/contributing/environment/cache.md). |
| `eviction/` | The pieces `evict.py` builds on: the shared and model cache units with their link grouping ([units.py](eviction/units.py)), the Nexus REST client and its `.env` reader ([nexus.py](eviction/nexus.py)), the Docker build-cache and running-tool probes ([docker.py](eviction/docker.py)), the removal of a denied unit inside the infra runner as the owner of its directory ([owners.py](eviction/owners.py)), and the per-cache rows `make cache-status` prints ([status.py](eviction/status.py)). |
| [`__init__.py`](__init__.py) | Owns `PROJECT_ROOT` and `ROLES_DIR` and imports nothing, so every module can read them without importing a cache. |
| [reset.py](reset.py) | Owns the `_reset_cache_for_tests()` orchestrator that clears every cache plus the shared fingerprint memo in one call. |

## When To Use Which 🎯

- Use `utils.cache.yaml.load_yaml(path)` (or `load_yaml_any(path)` when the YAML root is a list or scalar) whenever a CLI tool, filter, or library reads individual YAML files where the same path MAY be touched repeatedly within a single invocation.
- Import the cached getters directly from the domain module that owns them: `utils.cache.applications` for `get_application_defaults` / `get_variants` / `get_merged_applications`, `utils.cache.users` for `get_user_defaults` / `get_merged_users`, and `utils.cache.domains` for `get_merged_domains`. The cache-wide `_reset_cache_for_tests` is exposed at `from utils.cache.reset import _reset_cache_for_tests`.

The layers are orthogonal: `yaml.py` caches "this file's parsed root", the `applications`/`users`/`domains` modules cache "this aggregated, rendered payload". They do not invalidate each other and MAY both be active at the same time.

## Lifetime 🕒

Both layers are process-wide in-process caches. They intentionally do NOT track on-disk file mtimes; CLI tools are short-lived and the assumption "the on-disk file does not change while my process runs" holds. The single exception is `utils.cache.yaml.dump_yaml`, which writes through and evicts the cached entry for the path it just wrote so a tool that edits a file mid-run sees the new content on the next read.

A test run starts hundreds of short processes that read the same `meta/` files. While `PARSED_YAML_FOLDER` names a folder, a parsed file below `roles/` is stored there under its path, modification time and size, so a changed file is parsed again. The role defaults a play built are stored beside them, under the same three values of every file they come from ([role/defaults.py](role/defaults.py)). No other file is stored, because an inventory holds credentials, also one in the checkout. Nothing sets the variable in a deploy.

Inside a play the process boundary is the task: Ansible forks a fresh worker per task, so `_MERGED_APPLICATIONS_CACHE` and `_MERGED_USERS_CACHE` start empty in every worker. `get_merged_applications` therefore also accepts the play-scoped carrier variable `_INFINITO_APPLICATIONS_RENDERED` (payload plus cache key, registered in the `set_fact` layer and never in the fact cache, which `get_vars` deep-copies before every task; parked by the constructor stage and again after every role, every nested application load and every persisted token) and serves it when the key matches. The same action parks `_INFINITO_USERS_RENDERED`, which `get_merged_users` serves to templated reads under the applications key plus the token store digest and `inventory_hostname`. See [applications.md](../../docs/contributing/artefact/files/plugins/lookup/applications.md) and [users.md](../../docs/contributing/artefact/files/plugins/lookup/users.md) for the contract.

The role defaults do not depend on the play, so the workers of one task build them for those of every later task: `get_application_defaults` and `get_user_defaults` hand what they built to the parent through [forks.py](forks.py), and the callback plugin [warm_workers.py](../../plugins/callback/warm_workers.py) takes it over before the next fork. What goes through that file can reach a disk, so a cache that holds a credential (`_MERGED_USERS_CACHE`, `_MERGED_APPLICATIONS_CACHE`) MUST NOT use it. The plugin also loads the filter and test plugins there, which every worker that templates anything would import again.

While one render runs, the re-entry guard also holds that render's unrendered view and its cache key. A nested `get_merged_applications` call from a lookup inside a role template (`config`, `tls`, `domain`, ...) with the same key returns that view instead of copying and merging the role defaults again. The view is shared by every nested call of the render, so callers MUST NOT mutate it. The guard drops it when the render ends.

The cache holds a `LazyApplications` per key, which renders an application on its first read with the variables of the call that created it. `get_lazy_applications` hands it out as is, so `lookup('config', app, ...)` and `lookup('applications', app)` render only `app`, and `lookup('applications', lazy=True)` passes it on to the lookup plugins that read named applications; `get_merged_applications` renders the rest and returns one plain dict, and its `paths` argument renders only the named key paths of each application, which is all `get_merged_domains` reads and what `lookup('applications', paths=...)` passes on. Every consumer that needs the whole map (`lookup('applications')` without terms, the carrier, `applications_current_play`) still gets the plain dict.

The users follow the same split: `get_lazy_users` returns a `LazyUsers`, which renders a user on its first read, for `lookup('users', <key>)` and `lookup('config', <app>, 'users.<key>...')`; `get_merged_users` renders the rest and returns one plain dict.

## Test-Only Helpers 🧪

Each module owns a private `_reset()` that clears its own cache dicts. `utils.cache.reset._reset_cache_for_tests()` orchestrates all six (`base`, `applications`, `users`, `domains`, `yaml`, `files`) plus the shared fingerprint memo. Tests that exercise the cached paths MUST pick their reset through `utils.tests.caches.reset_caches(files_changed=...)` in `setUp`: `True` when they write or fake files the caches could hold, else `False`, which keeps the parsed file and YAML caches and clears only the rendered ones.

## Design Guidelines 📐

- You MUST NOT introduce a third parallel cache for the same concern. If you need to cache a derived shape, add a getter to the appropriate domain module (`applications`, `users`, or `domains`) that builds on the existing primitives.
- You SHOULD prefer the explicit cached getter over re-implementing the same memoisation in a calling module.
- You MUST NOT mutate values returned by `utils.cache.yaml.load_yaml`. The same dict instance is returned to every caller; callers that need to mutate MUST `copy.deepcopy()` the result first. Each domain getter documents whether it returns a fresh deep copy or the cached instance; respect that contract.
- You MUST keep dependencies inside this package minimal. Cache primitives MUST remain importable from filter plugins, lookup plugins, and CLI tools without dragging in heavy dependencies. **Specifically: `applications.py` MUST stay ansible-free at import time.** See CI runs 24934007615 / 24935979190 for the regression that motivated the split. Tests in `tests/unit/python/utils/cache/test_data.py::TestImportableWithoutAnsible` pin both the import-time and call-time invariants.

## Example Imports ✍️

```python
from utils.cache.yaml import load_yaml, load_yaml_any

from utils.cache.applications import (
    get_application_defaults,
    get_merged_applications,
    get_variants,
)
from utils.cache.users import get_merged_users, get_user_defaults
from utils.cache.domains import get_merged_domains

# Tests
from utils.cache.reset import _reset_cache_for_tests
```

## Schema 🗺️

```mermaid
flowchart TD
    decl["meta/services.yml<br/>a flag reading group_names<br/>114 role files"]
    ctor["01_constructor.yml:191<br/>applications_carrier"]
    fact["_INFINITO_APPLICATIONS_RENDERED<br/>per-host set_fact variable"]
    lookup["lookup('database', ...)<br/>and every applications consumer"]
    key["base.py:103<br/>_stable_variables_signature"]
    proc["_MERGED_APPLICATIONS_CACHE<br/>process-global dict"]
    render["base.py:198<br/>_render_with_templar"]
    consumer["database.py:121<br/>central_enabled = shared"]
    name["postgres_postgres<br/>vs pretix_database"]

    decl -->|"read by"| render
    ctor -->|"parks"| fact
    lookup -->|"computes"| key
    key -->|"1. looked up in"| proc
    proc -->|"2. miss: falls back to"| fact
    fact -->|"3. miss: renders"| render
    render -->|"substitutes group_names,<br/>then stores under key"| proc
    render --> consumer
    consumer -->|"selects"| name

    proc -.->|"TRIP-WIRE: read BEFORE the<br/>host's own carrier, so an inherited<br/>entry outranks it"| fact
    render -.->|"TRIP-WIRE: main process renders<br/>task names for one host; forked<br/>workers inherit that entry"| proc
    key -.->|"TRIP-WIRE: carrier.py:136 stringifies<br/>only one side, so a non-scalar key<br/>part silently never matches again"| fact
```

The key covers `group_names`. `domains.py` derives from the applications view and shares that dependency; `users` reads `group_names` nowhere.
