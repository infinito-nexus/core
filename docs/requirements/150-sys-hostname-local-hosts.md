# 150 - Local Hosts Entries for LAN-Only Deploys

## User Story

As an operator who deploys a host whose `DOMAIN_PRIMARY` exists in no DNS (a LAN-only host such as `hotel.domodekosmopolitoj`), I want [sys-hostname](../../roles/sys-hostname/) to write optional local `/etc/hosts` entries, so that the host resolves its own vhosts and the deploy no longer fails in the deferred OpenResty probe (`uri_probe_batch` of [deferred_probe.yml](../../roles/sys-stk-front-proxy/tasks/deferred_probe.yml)) with `Name or service not known`, and so that I can add my own static entries.

## Decisions

- `sys-hostname` owns the feature, because it already owns `/etc/hosts` (the `127.0.1.1 <host>.localdomain <host>` line of [00_core.yml](../../roles/sys-hostname/tasks/00_core.yml)). Operator decision 2026-12-14.
- The configuration lives in [meta/services.yml](../../roles/sys-hostname/meta/services.yml) under `hosts` and an inventory overrides it like any role configuration:
  - `applications.sys-hostname.services.hosts.self_resolve`: boolean, default `false`.
  - `applications.sys-hostname.services.hosts.entries`: list of `{ip, names: [...]}`, default `[]`.
- The role reads both through `lookup('config', 'sys-hostname', 'services.hosts...')`.
- `self_resolve: true` maps every domain of `lookup('deploy_domains', group_names)` to `127.0.0.1`. The lookup already lives in the shared [plugins/lookup/](../../plugins/lookup/deploy_domains.py) directory, so the role loads it without moving it.
- Everything lives in one marked block managed by `blockinfile`. With `self_resolve: false` and no `entries` the block is removed again.
- A name a manual entry lists keeps that address; self-resolution adds no second line for it.
- The block is written in the constructor stage, after the placement (which `deploy_domains` needs) and before the pre-flight checks and the deferred probe, because both resolve deploy domains on the target.
- The pre-flight domain check ([domains.yml](../../tasks/utils/constructor/preflight/domains.yml), `MODE_ASSERT`) keeps resolving through `getent hosts`. `getent` reads `/etc/hosts` through the `files` source of `nsswitch.conf`, so names in the block count as resolvable once the block is written first.
- The early `DOMAIN_TEST` DNS check of [01_constructor.yml](../../tasks/stages/01_constructor.yml) is skipped with `self_resolve: true`, since such a host deliberately uses no DNS for its own domains and that check runs before the block exists.
- Hosts inside a container skip the block like the hostname line, since the container runtime owns their `/etc/hosts`.

## Out of Scope

- `extra_hosts` of Docker containers: containers still resolve through DNS.
- LAN devices other than the target: the operator runs their own DNS later.
- Pinning the connection of the probes to an address.

## Approach

```mermaid
flowchart LR
    I[inventory applications.sys-hostname.services.hosts] --> V[inventory validate: IP + names per entry]
    I --> C[constructor: placement]
    C --> H[sys-hostname hosts.yml: blockinfile /etc/hosts]
    H --> P[pre-flight domains.yml: getent hosts]
    P --> D[deferred OpenResty probe]
```

## Acceptance Criteria

### Configuration

- [ ] [meta/services.yml](../../roles/sys-hostname/meta/services.yml) declares `hosts.self_resolve: false` and `hosts.entries: []`.
- [ ] An inventory sets both under `applications.sys-hostname.services.hosts` without a "Missing default" finding.

### Block

- [ ] With the defaults no managed block exists in `/etc/hosts`, and a block from an earlier deploy is removed.
- [ ] With `self_resolve: true` every deploy domain of the host resolves to `127.0.0.1` through `getent hosts` on the target.
- [ ] Every entry adds one `<ip> <names...>` line; IPv4 and IPv6 addresses are accepted.
- [ ] A name listed in an entry resolves to the entry's address even with `self_resolve: true`.
- [ ] The block is written before the pre-flight checks and the deferred vhost probe of the constructor stage.
- [ ] A LAN-only deploy with `self_resolve: true` passes the deferred OpenResty probe and, in `MODE_ASSERT`, the pre-flight domain check; the `DOMAIN_TEST` check is skipped.
- [ ] The managed block sits at the top of `/etc/hosts`, so its lines win over every other line, including the `127.0.1.1` hostname line when the host name is also a deploy domain.
- [ ] The `127.0.1.1` hostname line stays untouched.

### Validation

- [ ] `infinito administration inventory validate` reports an entry whose `ip` is no IP address, whose `names` is missing, empty or holds a name with whitespace or `#`, or which carries an unknown key, naming the inventory file and the entry index.
- [ ] A Jinja value in an entry is left to the deploy, which rejects the rendered entry with the same messages.

### Documentation

- [ ] The [README](../../roles/sys-hostname/README.md) of `sys-hostname` documents both keys, the precedence, the removal and the out-of-scope items.

## Tests

- [ ] Unit tests render the block from entries and deploy domains and resolve names first-line-wins, covering self-resolution, manual entries and their precedence.
- [ ] Unit tests feed valid and invalid entries to the shared validation, the inventory validator and the role filter.
- [ ] A negative control proves that the precedence test fails when self-resolved lines precede the manual entries.
