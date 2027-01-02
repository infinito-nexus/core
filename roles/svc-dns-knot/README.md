# Knot DNS

## Description

[Knot DNS](https://www.knot-dns.cz/) is an authoritative DNS server with built-in DNSSEC signing, zone transfers and dynamic updates.

## Overview

This role deploys Knot DNS as the authoritative server of the Semaphore workspace subzone, `services.semaphore.workspaces.dns.zone` of `web-app-semaphore`. It is the default `knot` DNS flavor.

## Features

- **Signed primary:** The first host of the role's group is the primary. It loads the zone file, signs the zone with DNSSEC (`dnssec-signing`, policy `ecdsap256sha256`) and notifies every further host of the group.
- **Secondaries by signed transfer:** Every further host runs a secondary that takes the signed zone by zone transfer from the primary. Transfers and notifies are signed with the TSIG key `transfer` (`secrets.credentials.transfer_tsig_secret`, hmac-sha256).
- **Public port 53:** Each server publishes port 53 over UDP and TCP on its host (`ports.public.dns`), so resolvers reach it on `networks.internet.ip4`. In the `standard` flavor on a compose host it publishes the port on `networks.internet.ip6` too, and the deploy fails when the server does not answer there. In swarm the port stays IPv4 only, as the overlay networks carry no IPv6.
- **Canary record:** The zone file holds the SOA, one NS and glue A record per host, an AAAA record for each host that answers on a global IPv6 address, and the TXT canary `_canary`, which the Playwright suite reads from every server on each address it publishes.

## Workspace keys

[tasks/workspace.yml](./tasks/workspace.yml) takes `WORKSPACE` (`ws-<uuid>`) and `WORKSPACE_ACTION`:

- `apply` creates the hmac-sha512 TSIG key `ws-<uuid>.<subzone>.` on the primary, adds one ACL with `action: update`, `update-owner: key`, `update-owner-match: sub-or-equal` and `update-type` A, AAAA, CNAME and TXT, reloads the server, and writes `server`, `port`, `key_name`, `key_algorithm` and `key_secret` to `tenant/data/ws-<uuid>-provision/dns` through `web-app-openbao` `utils/kv.yml`. So a workspace key changes only names at or below its own name, and only the provision runner of that workspace reads it.
- `destroy` removes the key and its ACL, reloads the server and deletes that OpenBao key.

The primary keeps the workspace keys in `workspaces.json` of its instance directory, mode `0600`; `apply` keeps an existing key. The keys and the transfer secret reach `knot.conf` only, which is rendered with mode `0400` under the masking of every credential task. The server reads it through a read-only bind of the volumes directory, not as a swarm secret or a single-file bind: both keep the content of the deploy, so the reload after `apply` would miss the new key and knot would answer its updates with NOTAUTH. In swarm the bind holds because knot is pinned to the manager, the stack host that renders the file.

## Delegation

The `knot` DNS flavor step of `web-app-semaphore`, [flavors/dns/knot/delegate.yml](../web-app-semaphore/tasks/flavors/dns/knot/delegate.yml), writes the delegation of the subzone into its parent Cloudflare zone: the longest active Cloudflare zone the token reads whose name is a proper suffix of the subzone, which the step asks the Cloudflare zones API for, so a deploy domain that is a Cloudflare zone of its own takes the delegation. A name with only a pending or moved zone is no parent, as such a zone answers no query. No such zone fails the deploy, and so does a parent name that carries a second zone of any status, which the Cloudflare records role could not tell apart. [flavors/dns/knot.yml](../web-app-semaphore/tasks/flavors/dns/knot.yml) includes the step behind its gates, as Ansible templates `delegate_to` and `loop` before a task's `when` but evaluates the `when` of an include before it loads the file. The step runs in the platform deploy on the stack host when `DNS_PROVIDER` is `cloudflare` and this role ran on the primary in the same deploy, never in a workspace task and never under the `route53` or `cloudflare` flavor:

- **Records:** The filters of [knot_delegation.py](../../plugins/filter/knot_delegation.py) build them from every host of the group, the primary first, named as in the zone file: one NS `ns<n>.<subzone>` per host, its glue A from `networks.internet.ip4`, and the DS. They are global filters, because the flavor step runs in `web-app-semaphore`, which does not load the plugins of this role. A host in the `standard` flavor whose `networks.internet.ip6` is a global address gets an AAAA beside its A, in the glue and in the zone file. Every other host gets none, and the step removes a glue AAAA that an earlier deploy wrote for it, so a host that returns to `legacy` leaves no address behind on which knot no longer listens. A unique local or loopback IPv6 address is never published. A host without an IPv4 address, or with a loopback one, fails the deploy.
- **DS:** `knot_ksk` reads `keymgr -j <subzone> list` on the primary and picks the current KSK, the newest ready KSK that is not retiring, against `now().timestamp()`: Ansible's `now()` is naive local time, which `timestamp()` reads as local, so that is the epoch in every controller time zone, where `now(utc=true)` would shift by the offset; `knot_ds` takes its SHA-256 DS from `keymgr <subzone> ds`. During a KSK rollover that is the new KSK, so the DS follows the rollover on the next platform deploy. A DS output without that key tag fails the deploy rather than publishing a DS that would make the subzone bogus.
- **Idempotence:** Every record goes through `sys-dns-cloudflare-records`, whose `cloudflare_records_converged` skips every record the zone already holds: first the NS and glue, then in a run of its own the DS, which replaces every other DS of the subzone. An NS record of a host that left the group stays until it is removed by hand.
- **Submission:** The `subzone` policy sets no `ksk-submission`, so Knot keeps a new KSK ready until it is confirmed by hand. Once the DS stands, the step runs `knotc zone-ksk-submitted <subzone>` on the primary while the current KSK is not yet active, so that KSK turns active and a KSK it replaces retires. `knot_submission` judges its result: `no key ready for submission` passes unchanged, and any other error fails the deploy, also one knotc prints with exit status 0.

## Host requirements

On a compose host knot binds port 53 on `networks.internet.ip4`, and in the `standard` flavor on `networks.internet.ip6` as well. Each must be an address of a host interface where port 53 is free. Zone transfers, notifies and workspace updates use IPv4 in every flavor. A wildcard bind would collide with the `.onion` split-DNS forwarder of `svc-net-tor` on the loopback and docker bridge addresses, and under Docker's nftables firewall backend (Arch Linux) its DNAT also catches the host's own lookups to Docker's embedded resolver `127.0.0.11`, which knot then refuses. A swarm port carries no host address, so in swarm port 53 of the node must stay free on every address. `svc-dns-unbound` publishes no host port; its consumers reach it on its own network. The delegation of the subzone (its NS, glue and DS records in the parent zone) is written by the platform deploy, see [Delegation](#delegation).

The swarm test lab cannot meet this: every lab node runs its own resolver on port 53. Swarm lab rounds therefore publish knot on port 1053 ([lab_ports.py](../../utils/tests/swarm/lab_ports.py)); compose and production keep port 53.

## Tests

- [test_acl.py](../../roles/svc-dns-knot/tests/unit/python/test_acl.py) renders `knot.conf` for a primary and a secondary and proves the update grants, the signing and the transfer, with negative controls.
- [test_conf_mount.py](../../roles/svc-dns-knot/tests/unit/python/test_conf_mount.py) proves that `knotc reload` rereads the `knot.conf` a workspace `apply` renders, with a secret, a single-file bind and a server path outside the bind as negative controls.
- [test_knot_delegation.py](../../tests/unit/python/plugins/filter/test_knot_delegation.py) proves the NS, glue and DS records of the knot filters against the zone file and `keymgr` output, the AAAA of a host with a global address and its removal in `legacy`, every record against the argument checks of `cloudflare_dns`, the active parent zone and the rollover, with negative controls.
- [test_knot_flavor.py](../../roles/web-app-semaphore/tests/unit/python/test_knot_flavor.py) proves that the flavor step templates nothing of the knot group before its gates, that its filters load without this role, its clock in every controller time zone, the order of the role runs and the KSK confirmation, with negative controls.
- [tests/e2e/playwright/test-subzone.js](./tests/e2e/playwright/test-subzone.js) queries every server of the group with the DNSSEC OK bit and expects a signed canary from each, the primary included; with a secondary in the group it also expects the same canary from all of them, and without one it skips only that comparison.
