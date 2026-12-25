# `meta/variants.yml` 🧬

Per-role matrix-deploy variant overrides. Each list entry declares one variant of the role's effective configuration; the development deploy CLI materialises one inventory folder per entry so every variant can be exercised against a real host.
For general documentation rules such as links, writing style, RFC 2119 keywords, and Sphinx behavior, see [documentation.md](../../../documentation.md).
For how the file is consumed at runtime (folder-per-round model, `--variant` / `--full-cycle`, cleanup behaviour), see [variants.md](../../../design/variants.md).

## Placement 📁

- The file MUST live at `roles/<application_id>/meta/variants.yml`.
- It MUST NOT be named `meta/inventory.yml`. The Ansible language server auto-applies the inventory schema to that filename, and the variant list does not satisfy it.
- A role MAY omit the file entirely. The loader then exposes exactly one variant equal to the assembled per-role meta payload (`meta/services.yml` + `meta/server.yml` + `meta/rbac.yml` + `meta/volumes.yml` + `apply_schema()`'d `meta/secrets.yml`) unchanged.

## File Format 📋

- The top-level node MUST be a YAML list. A non-list root is a hard error.
- Each list entry MUST be either:
  - the empty mapping `{}` (the canonical no-override entry), or
  - a YAML mapping that mirrors the assembled application payload, so it can override anything reachable under `applications.<app>.<root>` (see [layout.md](../../../design/role/services/layout.md)). Every root is the name of a `meta/` topic — `services`, `server`, `rbac`, `volumes`, `secrets`, `addons`, `csp`, `domains`, `networks`, `info`, `users` — because the entry is baked into `host_vars` raw, which makes its top-level key the inventory path. A key no `meta/<topic>.yml` produces lands where nothing reads it and the override is silently discarded; `TestVariantTopLevelKeys` in [test_layout.py](../../../../../tests/lint/ansible/roles/meta/test_layout.py) rejects it.
- The literal `null` is normalised to `{}` so a bare `- ` list item stays valid.
- Scalars at entry level (numbers, strings, lists) are rejected.
- Variants are addressed by their **zero-based index** in the list.

## Entry Semantics 🧩

A **variant** is the role's assembled per-role meta payload (the same payload `applications.<app>` exposes; see [layout.md](../../../design/role/services/layout.md)) deep-merged with the matching list entry. The deep-merge follows the same rules as the [`applications`](../plugins/lookup/applications.md) lookup: dictionaries merge recursively, scalars and lists are replaced, and the entry has precedence.

- Entry `{}` produces the unchanged assembled payload.
- An entry with overrides produces a derived shape (for example WordPress Multisite domains).
- Variant 0 is the canonical baseline. The first entry SHOULD manually enumerate every dynamic service-key declared in `meta/services.yml` and pin each one to `enabled: true, shared: true`. The literal-true pins document the role's "all dynamics on" maximum-footprint deploy shape that every non-baseline variant either re-affirms or explicitly disables (see [test_non_baseline_explicit_disables.py](../../../../../tests/integration/roles/meta/variants/test_non_baseline_explicit_disables.py)).
- `{}` is permitted only when `meta/services.yml` declares no dynamic-enabled service-key, so there is nothing for the baseline to pin (for example pure matrix-driver roles such as `svc-bkp-volume-2-local`, whose every service-key originates in `variants.yml`).
- A service-key whose `meta/services.yml` entry carries `mandatory: true` is one the role cannot deploy without, such as the SSO gate of `web-app-proxmox`. Its dynamic flags MUST be pinned `true` by some variant and MUST NOT be pinned `false` by any; [test_coverage.py](../../../../../tests/integration/roles/meta/variants/test_coverage.py) enforces both and drops the `false` pin it demands of every other dynamic flag.

## Pinning A Partner's Variant 📌

A round hands every role the round index and clamps to variant 0 when the role has fewer entries. A pairing therefore holds only while both variant lists happen to agree on an index, and it breaks silently once the partner has fewer variants than the round.

A `# variant-pin:` comment on the line above a service entry forces the partner into one variant for that round:

```yaml
- services:
    # variant-pin: web-app-nextcloud#3
    nextcloud:
      enabled: true
      shared: true
```

The token follows the `role#variant` form used by the priority slots. `#reciprocal` resolves to the partner's variant that switches this role back on, so neither side tracks the other's index. It needs exactly one such variant; where the partner has several, name the index of one of them:

```yaml
    # variant-pin: web-app-nextcloud#reciprocal
```

It needs exactly one such variant; where the partner has several, name the index of one of them, as `web-app-nextcloud#3` does above.

`#without-<key>` resolves to the partner's one variant whose `services.<key>.enabled` is the literal `false`. Use it to cut a transitive chain the carrier does not need, where the partner never gates on the carrier and `#reciprocal` therefore has nothing to find. It needs no reciprocity, only exactly one matching variant; none or several raise `VariantPinError`. Unlike a bare index it keeps working when the partner gains a variant:

```yaml
    # variant-pin: web-svc-mirror#without-prometheus
    tor:
      enabled: true
```

The marker is a comment, so it never reaches the merged services map or `host_vars`. It applies only to the variant entry it stands in; the same role's other variants are unaffected. A primary app keeps the index the sweep assigned it and no pin overrides it.

A pin is in force only while the role carrying it is part of the round's include and runs the variant the marker stands in. A pin in a role the round does not deploy changes nothing. The round starts every role on its clamped index and recomputes the include and the pins in force until the assignment no longer changes; pins that never settle raise `VariantPinError`. [test_variant_pin_fixed_point.py](../../../../../tests/integration/roles/meta/variants/test_variant_pin_fixed_point.py) settles every round the matrix plans (each role as the only primary, in each of its variants) and fails when a round raises `VariantPinError`, or when a pin in force stands above a service entry the carrier runs with `enabled: false` in that round. Place a pin only above an entry the variant keeps enabled: the guide host `docs` stays on for the primary app alone, so a pin above `docs` fails the guard in any round that pulls the role in as a dependency running that variant.

### How A Round Settles Its Pins 🔁

`resolve_round` in [variants.py](../../../../../utils/roles/applications/variants.py) runs this loop for every round; the planner, `affected` and the budget lint read its result:

```mermaid
flowchart TD
    start["Every role on its clamped index"] --> include["Resolve the round's include from the current assignment"]
    include --> pins["Collect the pins of the roles in the include, at their current index"]
    pins --> assign["New assignment: clamped indices, overridden by the collected pins"]
    assign --> same{"Assignment unchanged?"}
    same -->|yes| settled["Settled: the round deploys this include with these variants"]
    same -->|no| seen{"Assignment seen before?"}
    seen -->|yes| error["VariantPinError"]
    seen -->|no| include
```

A pin of a role outside the include does not count, and neither does a pin above an entry the carrier runs switched off:

```mermaid
flowchart LR
    subgraph round["Round of the primary app"]
        primary["Primary app, keeps its index"]
        partner["Partner role"]
        carrier["Carrier role in the include"]
    end
    outside["Carrier role outside the include"]
    carrier -->|pin above an enabled entry: in force| partner
    outside -.->|pin: not in force| partner
```

Two roles pinning the same partner to different variants in one round raises `VariantPinConflictError` before an inventory is written. An index that no longer points at the reciprocating variant is caught by [test_variant_pins.py](../../../../../tests/integration/roles/meta/variants/test_variant_pins.py); `#reciprocal` and `#without-<key>` each need exactly one candidate variant on the partner or they raise.

## Credentials Interaction 🔐

A variant entry MAY toggle `services.<key>.enabled+shared` to pull additional shared providers into the round's closure (for example `services.ldap.enabled: true` to add `svc-db-openldap`).

The credential generator participates in this overlay so the providers a variant enables receive their schema-defined credentials in the inventory before deploy time.
See [Credentials Generation](../../../design/variants.md#credentials-generation-) in the design doc for the full CI/CD vs standalone flow and the involved CLI flags.

## Example 📝

```yaml
# roles/web-app-wordpress/meta/variants.yml

# variant 0: canonical Single-Site deploy with every dynamic flag on.
- services:
    dashboard:
      enabled: true
      shared: true
    matomo:
      enabled: true
      shared: true
    oauth2:
      enabled: true
      shared: true

# variant 1: Multisite deploy across blog/shop/news subdomains.
- server:
    domains:
      canonical:
        - "blog.{{ DOMAIN_PRIMARY }}"
        - "shop.{{ DOMAIN_PRIMARY }}"
        - "news.{{ DOMAIN_PRIMARY }}"
  services:
    dashboard:
      enabled: true
      shared: true
    matomo:
      enabled: true
      shared: true
    oauth2:
      enabled: true
      shared: true
    wordpress:
      multisite:
        enabled: true
```

This declares two variants. Variant 0 pins every dynamic service-key from `meta/services.yml` to `enabled: true, shared: true` so the maximum-footprint baseline is explicit. Variant 1 keeps the same dynamic flags on and additionally flips Multisite on against three canonical domains.

## Adding A Variant ➕

1. Edit `roles/<application_id>/meta/variants.yml` (create the file if absent).
2. Make sure variant 0 pins every dynamic service-key from `meta/services.yml` to `enabled: true, shared: true`.
3. Append a list entry for the new variant. For every dynamic service-key variant 0 enables, the new entry MUST either keep it on (re-pin `enabled: true, shared: true`) or explicitly disable it (`enabled: false, shared: false`). Add the variant-specific overrides that justify the new entry.
4. If the new variant relies on cleanup steps that the standard inter-round entity purge does not cover, extend the role's purge handling. The matrix wrapper invokes the standard purge between rounds for every app whose variant changed.
5. Add or extend the deep-merge edge-case tests in [test_variants.py](../../../../../tests/unit/python/utils/cache/test_variants.py) when the new variant exercises behaviour beyond the existing fixtures (for example list replacement vs. nested scalar override).

## What Not To Do 🚫

- You MUST NOT put per-environment overrides into `inventories/<env>/default.yml` for cases that belong to a single role; use this file instead. The environment inventory keeps only cross-cutting environment knobs.
- You MUST NOT introduce conditionals or templating tricks at the variant-list level. The deep-merge is straight YAML; complex shape decisions belong inside the role itself.
- You MUST NOT name the file `meta/inventory.yml` for any reason. See the placement rule.
