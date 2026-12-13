# 142 - IPv6 Next to IPv4 Everywhere

## User Story

As an Infinito.Nexus administrator, I want IPv6 supported natively everywhere next to IPv4, so that the platform serves IPv6 clients and IPv6-only peers, has room for more internal networks, keeps running on IPv4-only infrastructure, and never loses IPv4.

The administrator's three demands:

1. Internal IPv6 Docker routing, so that more networks fit.
2. Internal traffic prefers IPv6, while IPv4 stays supported for legacy infrastructure (for example a company whose routers only speak IPv4) through a standard flavor and a switch.
3. Every role MUST be analysed for IPv6 support, and fixed where support is missing.

All work happens on one branch, `feature/network-ipv6`, end to end, and merges once.

## Problem

State on `main` (`f3004142ef`):

- **Role networks are IPv4 only.** `utils/networks/render.py` renders one IPAM subnet per role network and no `enable_ipv6`. `roles/sys-svc-container/templates/daemon.json.j2` has no IPv6 pool.
- **Subnets are hand-picked from `192.168.0.0/16`** (`NETWORK_ROLE_SUBNET_POOL` in `group_vars/all/08_networks.yml`). About 125 role subnets are taken. `192.168.0.0/24` and `192.168.1.0/24` equal common office LANs. `web-svc-coturn` (`192.168.68.0/24`) lies inside `NETWORK_NESTED_DOCKER_ADDRESS_POOLS` (`192.168.68.0/22`), and `web-svc-collabora` (`192.168.67.0/24`) equals `NETWORK_NESTED_DOCKER_BIP`. `web-svc-api` uses a `/28`. `web-app-bigbluebutton` (`10.7.7.0/24`) and `web-app-openpost` (`192.88.99.0/24`, required by OpenPost's SSRF guard, see `roles/web-app-openpost/Administration.md`) sit outside the pool through `local.outside_pool`.
- **Network tooling assumes IPv4.** `utils/networks/address.py` matches dotted octets. `plugins/lookup/role_subnets.py` returns one subnet. `tests/integration/infrastructure/networks/test_unique_valid_and_mapped.py` forces `IPv4Network`.
- **Services inside containers bind IPv4 only.** 38 role templates bind `0.0.0.0` (for example `roles/svc-dns-unbound/templates/unbound.conf.j2`, `roles/web-app-gitlab/templates/config/gitlab.yml.j2`, `roles/web-app-odoo/templates/odoo.conf.j2`), and more bind `127.0.0.1` inside the container. On a dual-stack network, a glibc client tries the IPv6 address first and such a service refuses it.
- **IPv4 pins and allowlists.** Unbound pins `ipv4_address` (`roles/svc-dns-unbound/templates/compose.yml.j2`, `dns_resolver: 192.168.208.53` in its `meta/networks.yml`), listens on `0.0.0.0` and sets `do-ip6: no`. Mastodon allow-lists the Postgres IPv4 subnet (`MASTODON_ALLOWED_PRIVATE_ADDRESSES`). The Postgres and MariaDB init tasks connect from the host to `127.0.0.1`.
- **Resolvers drop AAAA.** `ipv6=off` in `roles/sys-svc-webserver-core/templates/nginx.conf.j2` and `roles/svc-cache-package/templates/upstreams.conf.j2`.
- **Host listeners without an IPv6 twin.** The LDAPS stream (`roles/svc-db-openldap/templates/nginx.stream.conf.j2`, which also lacks a space before `ssl`) and the package cache `listen`.
- **Public ports are IPv4 only.** Mail binds `networks.internet.ip4` (`roles/web-app-stalwart/templates/compose.yml.j2`, `roles/web-app-mailu/vars/main.yml`). `plugins/lookup/container_ports.py` neither brackets IPv6 addresses nor takes more than one address per term.
- **AAAA records ignore any switch.** The apex AAAA in `roles/sys-svc-dns/tasks/01_apex.yml` is written whenever `ip6` is non-empty, and the merged default of `ip6` is `::1`. `roles/sys-dns-wildcards/vars/main.yml` hardcodes `ipv6_enabled=true`.
- **Two switches in effect.** `NETWORK_IPV6_ENABLED` drives resolver flags (Bluesky, mirror, Docker DNS directive), Nextcloud's `disable_ipv6` sysctl and BigBlueButton's `ip6_enabled`, while the AAAA records ignore it.
- **Security gaps that IPv6 widens.** coturn runs on the host network without `--denied-peer-ip` and advertises `--external-ip=::1` when `ip6` is unset. The Tor egress guard (`roles/svc-net-tor/templates/nftables.conf.j2`) matches `ip saddr` and `ipv4_addr` sets only. MCP rate limits (`roles/sys-svc-proxy/templates/mcp/zones.conf.j2`) key on the full address, so one IPv6 client owns a whole /64.
- **WireGuard** supports an IPv6 underlay (`underlay: ipv6`) but tunnel addresses are IPv4 only (`HOST_PREFIX_32` in `cli/administration/inventory/mesh/write.py`, IPv4 forwarding only in `roles/svc-net-wireguard/tasks/00_core.yml`).
- **Swarm** publishes the proxy `mode: host` into overlays without IPv6 (`roles/svc-prx-openresty/templates/compose.yml.j2`).

What already works: the Compose HTTPS edge listens on `[::]` through the host network, `DOCKER_BIND_HOST` is `127.0.0.1`, and `userland-proxy` is `false`.

## Decisions

1. **IPv4 is never removed.** No network, bind, record or route loses IPv4, in any flavor. There is no IPv6-only mode, no NAT64 and no DNS64.
2. **One switch, two flavors.** `NETWORK_IP_FAMILIES` is a list of families, settable per host. `standard` is `[ipv6, ipv4]`; `legacy` is `[ipv4]`. It replaces `NETWORK_IPV6_ENABLED`, which is deleted. `legacy` renders today's files byte for byte, apart from the security fixes of decision 12 and the address scheme of decision 4, and publishes AAAA records as `main` does: only for a global `ip6`. The switch governs internal IPv6; an IPv4-only site has no global `ip6` and therefore publishes no AAAA record. `standard` requires a global IPv6 address on the host and an IPv6 default route. In nested Docker, the development and CI stack, a ULA address outside `NETWORK_ULA_PREFIX` stands in for the global one, because GitHub-hosted runners have no IPv6 uplink; it publishes no AAAA record. The shipped value stays `[ipv4]` until every other criterion holds; then the inventory CLI writes `standard` for new inventories, and existing inventories keep their value.
3. **Internal networks are dual-stack in `standard`.** Every role network carries its IPv4 subnet and an IPv6 /64. Each client runtime picks the family by its own policy: glibc (Debian-based images) tries the ULA first, musl (Alpine) and Go try IPv4 first. Both work, and no image's `gai.conf` is patched. The proxy-to-app hop stays `127.0.0.1`: with `userland-proxy: false`, Docker cannot forward a port published on `[::1]`.
4. **Addresses come from a family-neutral index.** Each pool role network declares a stable `index` in `meta/networks.yml` instead of a literal subnet. The IPv4 network is slot `index` of `10.192.0.0/12` (4096 /24 slots; a role may declare a longer prefix inside its slot, like `web-svc-api`'s /28). The IPv6 /64 is slot `index` of the deployment ULA's role /52. Neither family is derived from the other. Indexes are assigned once and never change; the uniqueness test suggests the next free index. Roles with `outside_pool: true` keep their literal IPv4 subnet and receive an IPv6 /64 by index like every other role. Platform IPv4 blocks: `10.192.0.0/12` role networks, `10.208.0.0/12` Docker default pool, `10.240.0.0/12` Tor virtual network, all inside `10.192.0.0/10`.
5. **One private IPv6 /48 per deployment.** `NETWORK_ULA_PREFIX` is a random RFC 4193 /48, generated once by the inventory CLI and stored in the inventory. It is never shipped as a default. Layout: `:0000::/52` role networks, `:1000::/52` Docker default pool, `:2000::/56` Swarm gateway bridge and ingress, `:2100::/56` WireGuard tunnels, `:2200::/56` nested Docker. Containers reach the outside through NAT and never get globally routed addresses.
6. **Every role is audited, and the audit gates IPv6.** Every `meta/networks.yml` carries `ipv6.state`: `pending`, `verified` or `unsupported`. A role without `meta/networks.yml` is classified by the audit report as having no network surface when it holds no listen, bind, address, resolver or firewall code; otherwise it adds a `meta/networks.yml` with only the `ipv6` block. A role may be `verified` only when the static lint, the runtime probe and the role's own tests pass in both flavors. A role network becomes dual-stack only when its role is `verified`; a shared network only when its provider and every attached consumer are `verified`. An `unsupported` role keeps working over IPv4.
7. **Missing IPv6 support upstream is fixed upstream.** When the software a role ships lacks IPv6 support, the order is: (1) open an issue in the upstream project, (2) open a pull request there with the fix, (3) mark the role `unsupported` and work on other roles until the pull request is merged and released, then bump the role and verify it. `unsupported` requires `ipv6.issue` and `ipv6.pr`, the URLs of the upstream issue and pull request. Hacks and workarounds in the role are avoided; where one is unavoidable, it is documented by an issue in `infinito-nexus/core`, recorded as `ipv6.workaround`, so that it is removed once upstream ships the fix.
8. **Binds follow the network.** On a dual-stack network every in-container listener serves both families; on an IPv4-only network it binds IPv4 as today. `lookup('bind_any', …)` renders each bind in the form its software needs: one wildcard where the `::` socket also accepts IPv4 (Go), one wildcard per family where IPv6 sockets are `IPV6_V6ONLY` (nginx, asyncio), or the software's own every-family token (uvicorn). `legacy` stays byte-identical, a bind that `main` renders as a literal `::` keeps it in every flavor, and kernels booted with `ipv6.disable=1` keep working wherever they work on `main`.
9. **AAAA records come last.** An AAAA record is published only for a global address. In `standard`, that address must also be present on the host, and an IPv6 probe of every domain on that host must have passed in the same deploy: the domains share the address and its apex and wildcard records, so one failed domain withholds every AAAA record. In `legacy`, publishing stays as on `main`, so a host that serves IPv6 today keeps its records after an upgrade. Whenever AAAA publication is off, the deploy withdraws the AAAA records of the apex and of every wildcard it manages, so no record keeps pointing at an address the host no longer serves. Let's Encrypt validates over IPv6 first when an AAAA exists, so a wrong record breaks certificate renewal.
10. **Mail.** Inbound mail is served on both families. Outbound SMTP stays on IPv4 until a check proves the IPv6 address has a PTR record that resolves back to it; only an operator flag backed by that check lifts the pin.
11. **Swarm and WireGuard.** Swarm cannot disable IPv4 on overlays and its VIP load balancer is IPv4 only, so Swarm overlays are dual-stack with the IPv4 VIP. `standard` is refused in Swarm mode until the Swarm edge proves IPv6. WireGuard meshes gain `overlay: ipv4 | dual` next to `underlay`; sites behind IPv4-only routers keep `underlay: ipv4`.
12. **Security invariants.** Every commit on the branch keeps all of them:
    - IPv6 never exposes more than IPv4: open ports on the public IPv6 address ⊆ open ports on the public IPv4 address.
    - `DOCKER_BIND_HOST` stays `127.0.0.1`; the local port band is never bound to `::` or `0.0.0.0` on the host.
    - Trust lists (trusted proxies, `mynetworks`, Mailu `SUBNET`/`RELAYNETS`, Unbound access rules) gain exactly the /64s of the networks whose IPv4 subnets they already list, never `fc00::/7` or `fe80::/10`.
    - `userland-proxy` stays `false`, so no public IPv6 client is rewritten to a private source address.
    - Every address-based control (rate limits, allowlists, guards, denylists) covers IPv6; IPv6 rate-limit keys aggregate to the /64.
13. **Forwarding without losing the uplink.** Where IPv6 forwarding is enabled, the current `all` and `default` values are read first, and an uplink that uses SLAAC gets `accept_ra=2`.

## Rejected Alternatives

- **IPv6-only internal networks, with or without NAT64.** It cuts IPv4. The DB init tasks connect to `127.0.0.1` from the host, Unbound pins an IPv4, Swarm cannot disable IPv4 on overlays, the Tor virtual network is IPv4, and DNSSEC validation breaks behind DNS64.
- **IPv6 at the edge only.** It misses demands 1 and 3.
- **Dual-stack for every network at once, without the audit.** glibc clients try IPv6 first and the `0.0.0.0` services refuse them; database drivers have no Happy Eyeballs fallback.
- **Deriving each /64 from the IPv4 subnet.** It ties IPv6 to the old pool and to every IPv4 change.
- **A fixed ULA prefix in `group_vars`.** Every deployment would share it, against RFC 4193.
- **Binding `DOCKER_BIND_HOST` to `::`.** It would publish every backend on every interface.
- **Keeping `192.168.0.0/16`.** LAN clashes and fewer than 135 free /24s remain.

## Open Questions

- **S-1 Docker:** on both firewall backends (iptables on Debian, nftables on Arch), is NAT the default for a ULA pool, and does a Debian image resolve a dual-stack name to the ULA while an Alpine image resolves it to IPv4? Answered by a fork-CI spike with `nft list ruleset` and `getent ahosts` evidence.
- **S-2 Swarm:** do overlays accept an IPv6 subnet next to IPv4, what does service DNS return, and does `docker_gwbridge` with IPv6 let `mode: host` publishing accept IPv6, or must the proxy use the host network?
- **S-3 TURN consumers:** do Jitsi, BigBlueButton or Nextcloud Talk need to relay to internal addresses once the peer denylist is active? Answered for Nextcloud Talk: yes. With `direct_media: false` browsers reach Janus only through the relay, and run 47678656563 logged 633 refusals of its bridge address. Operator decision 2026-12-06: Janus is pinned to host `networks.local.turn_peer_host` of its own subnet and coturn allows exactly the declared `/32`s. coturn 4.19.2 refuses `fc00::/7` and `fe80::/10` peers unconditionally, so relayed Talk media stays on IPv4 in `standard` too. Jitsi and BigBlueButton remain open. Swarm remains open as well. There, coturn joins only its own stack network, not the Nextcloud overlay, because `docker stack deploy` ignores its `network_mode: host`. Run 47913383399 `web-app-nextcloud#0` Swarm Arch passed the six-person call spec in 67 s. The spec does not assert which candidate pair carries the media, so it is unproven whether relayed media reaches Janus in Swarm.
- **OpenPost:** its SSRF guard refuses private ranges, so it may refuse its own ULA. Which IPv6 range, if any, does it accept for its role network, or does it need an upstream issue and pull request (decision 7)?

## Acceptance Criteria

### Security baseline

- [x] coturn renders `--denied-peer-ip` for `0.0.0.0/8`, `10.0.0.0/8`, `100.64.0.0/10`, `127.0.0.0/8`, `169.254.0.0/16`, `172.16.0.0/12`, `192.168.0.0/16`, `::1`, `::ffff:0:0/96`, `64:ff9b::/96`, `fc00::/7` and `fe80::/10`.
- [x] A TURN allocation toward a `192.168.x.y` peer is refused in a Compose CI run.
- [x] A TURN allocation toward `[::ffff:127.0.0.1]` is refused in a Compose CI run.
- [x] A TURN allocation toward `169.254.169.254` is refused in a Compose CI run.
- [x] A TURN allocation toward the gateway of coturn's own role network, inside `NETWORK_ROLE_INDEX_POOL`, is refused in a Compose CI run. Run 47913383399, `web-svc-coturn#0` Compose Arch: the probe toward `10.192.68.1` got `channel bind: error 403` on the first attempt in both rounds, and passed in `web-app-nextcloud#0` and `web-app-bigbluebutton#0` as well.
- [x] coturn renders `--allowed-peer-ip` for exactly the TURN peer addresses of the roles deployed on the host, each host `networks.local.turn_peer_host` of the role's effective `networks.local.subnet`, and `--no-tcp-relay`.
- [x] Nextcloud pins Janus to its TURN peer address on its own network in compose.
- [x] The six-person Nextcloud Talk call spec passes in a Compose CI run with the denylist active. Run 47913383399, `web-app-nextcloud#0` Compose Arch, on the index addresses: coturn rendered `--allowed-peer-ip=10.192.41.250`, Janus `ipv4_address: 10.192.41.250`, the non-public peer refusal assertion passed, and `nextcloud talk call holds more than five participants` passed in both the sync and async rounds.
- [x] coturn renders no `--external-ip` for an `ip6` that is empty or `::1`.
- [x] The rendered Tor egress guard drops IPv6 traffic to every port it guards for IPv4.
- [x] An `ip6` that is empty, `::1` or not global produces no apex AAAA task.
- [x] `roles/sys-dns-wildcards/vars/main.yml` no longer hardcodes `ipv6_enabled=true`.
- [x] Many source addresses from one IPv6 /64 share a single MCP rate-limit bucket, and IPv4 keys are unchanged.
- [x] A unit test fails when `daemon.json` renders `userland-proxy` other than `false`.
- [x] A lint fails when `DOCKER_BIND_HOST` resolves to anything other than loopback outside nested Docker.

### Switch and flavors

- [x] `NETWORK_IP_FAMILIES` exists, and the repository holds no reference to `NETWORK_IPV6_ENABLED`.
- [x] Bluesky, the mirror, the Docker DNS directive, Nextcloud and BigBlueButton read `NETWORK_IP_FAMILIES`.
- [ ] In `legacy`, every rendered template equals its rendering on `main`, apart from the security-baseline changes and the address scheme.
- [x] In `legacy`, an AAAA record is published only for a global `ip6`, as on `main`. `NETWORK_AAAA_ENABLED` reads `networks.internet.ip6` alone, so both flavors share one gate: `tests/unit/python/group_vars/test_aaaa_enabled.py` renders it under `StrictUndefined` without `NETWORK_IP_FAMILIES`, publishes for `2a01:4f8::1`, refuses empty, loopback, ULA, link-local, documentation, IPv4-mapped and multicast addresses. The apex, wildcard and Bluesky AAAA records follow `NETWORK_AAAA_PUBLISHED`, which adds the IPv6 probe of decision 9 in `standard` only, so `legacy` still publishes on the address alone.
- [x] Preflight fails in `standard` when `ip6` is not a global address listed in the host's facts. In nested Docker it also accepts a ULA `ip6` outside `NETWORK_ULA_PREFIX`. Run 48632537566, `web-app-matomo#0` compose Debian: the family check passed with the nested ULA `fd53:73a7:1db0::10`; the refusals are covered by `tests/unit/python/utils/preflight/test_families.py`.
- [x] Preflight fails in `standard` when the host has no IPv6 default route in any routing table. The same run probed `ip -6 route show default table all` and passed; a missing, unreachable or prefix-only route is refused in `tests/unit/python/utils/preflight/test_families.py`.
- [x] Preflight fails in `standard` when `NETWORK_ULA_PREFIX` is missing, is not a valid `fdXX:XXXX:XXXX::/48`, or is `fd00::/48`. The same run passed with the prefix the inventory CLI pinned, `fd3f:6fa1:8374::/48`; every defect is refused in `tests/unit/python/utils/networks/test_ula.py` and reaches the check through `tests/unit/python/utils/preflight/test_families.py`.
- [ ] Preflight fails in `standard` in Swarm mode until the Swarm criteria below pass, and the refusal is removed once they do.
- [ ] Setting the flavor back to `legacy` and deploying removes IPv6 from role networks and in-container listeners, keeps the AAAA records of a global `ip6`, and leaves IPv4 unchanged.

### Addressing

- [x] The inventory CLI generates a random RFC 4193 /48 into `NETWORK_ULA_PREFIX`, and no default value exists.
- [x] A lookup maps a role network's `index` to its IPv4 network in `10.192.0.0/12` and its IPv6 /64 in the role /52, both deterministic.
- [x] The lookup returns the fixed /52 and /56 blocks of decision 5.
- [x] The overlap check covers both families and includes the Docker pool, the Tor virtual network, the mesh pools and the nested Docker pool.
- [x] `utils/networks/address.py`, `plugins/lookup/role_subnets.py` and `utils/networks/render.py` handle IPv4 and IPv6 networks.
- [x] The network uniqueness test checks both families with `ip_network` and suggests the next free index on a collision.
- [x] The applications lookup derives every role subnet from the play's `NETWORK_ROLE_INDEX_POOL`, the variable the preflight plan and the Tor egress guard read, and its cache key includes that pool.
- [x] The applications lookup and `lookup('address_plan', 'role', …)` share one `prefixlen` rule: without it, a role network is its whole /24 slot.
- [x] Preflight fails in Swarm mode when the hosts of the swarm set different `NETWORK_ROLE_INDEX_POOL` or `NETWORK_ULA_PREFIX` values. Run 47913383399, `web-app-nextcloud#0` Swarm Arch: the agreement assert ran on the manager, both workers and the NFS server with the pinned `fd7a:5002:655d::/48` and passed; the refusal for each variable is covered by `tests/unit/python/utils/preflight/test_plan.py` and `tests/unit/python/plugins/filter/test_preflight.py`.

### Address migration

- [x] Every pool role network in `meta/networks.yml` declares an `index` and no literal `subnet`.
- [x] A lint fails on a new literal `192.168.` role subnet outside `outside_pool`.
- [x] `web-svc-api` keeps its /28 inside its slot.
- [x] No role network overlaps the nested Docker pool or the nested Docker bridge.
- [x] Unbound's resolver address is derived from its network, and Mailu reads it from the lookup.
- [x] Mastodon's allow-listed Postgres network is read from the lookup.
- [x] A make target migrates a running host: it stops the stacks, removes the old networks and deploys, leaving volumes untouched. `make compose-network-migrate` updates every app of the running stack with `--migrate`, which `tests/unit/python/scripts/tests/deploy/local/deploy/container/update/test_all.py` pins; the two fork-CI runs below prove what the flag does.
- [x] Fork CI deploys `main`, runs the migration on the same host, and every role test passes afterwards. Run 48293716591 deployed `main` at `39d324e4e4`, then the branch with `--migrate` on the same host, for `web-app-matomo#0`, `web-app-fider#0`, `web-svc-coturn#0` and `web-app-nextcloud#0` (compose, Arch): every play ended with `failed=0`, and the volume check found every named volume kept. Run 48675141091 repeated it for `web-app-matomo#0` in `legacy` from `main` at `1cc9f5cd1b` with the deploy's backup on: the migration stopped 11 stacks and removed 5 shared networks, the backup ran before the stacks came back, a second pass moved nothing, all 13 named volumes were kept, the parity check found 0 unexplained lines in 11 changed files, and the backup restore drill passed on the migrated host.

### Edge

- [x] `container_ports` brackets IPv6 addresses.
- [x] `container_ports` accepts a list of addresses per term and emits one mapping per address. Empty entries are dropped, so an unset IPv6 bind host leaves the IPv4 output unchanged; a list without any address is refused rather than published on every interface.
- [x] `DOCKER_PUBLIC_BIND_HOST_V6` exists and is empty in `legacy`. In `standard` it is the host's `ip6`, or `::` in nested Docker: `tests/unit/python/group_vars/test_public_bind_host_v6.py`. `lookup('public_bind_hosts', …)` adds it next to `DOCKER_PUBLIC_BIND_HOST` only while the role's network is dual-stack, because without `userland-proxy` Docker forwards an IPv6 host port only to a container with an IPv6 address, and it refuses an address that is not global IPv6: `tests/unit/python/plugins/lookup/test_public_bind_hosts.py`.
- [x] The LDAPS stream listens on `[::]` as well, and its `listen` line has a space before `ssl`. The twin renders only while `NETWORK_IPV6_ACTIVE`, so `legacy` gains only the space: `tests/unit/python/roles/svc-db-openldap/test_nginx_stream.py`.
- [x] The static lint fails on a `verified` role with an nginx `listen` that serves one family only: a bare, `*:` or `0.0.0.0:` port without its `[::]` twin, or a `[::]` port without its IPv4 twin unless it sets `ipv6only=off`. TCP and UDP (`quic`) pair separately, and a target that is a whole Jinja expression pairs the `[::]` twin of the same expression: `listen_pair_findings` in `utils/networks/audit.py`, `tests/unit/python/utils/networks/test_audit.py`.
- [x] A deploy-time probe requests every domain of the host over IPv6 before the DNS step. `roles/sys-svc-dns/tasks/ipv6_probe.yml` runs in `standard` ahead of the provider step and sends one GET per domain to `[ip6]:80` with the domain as Host header. Fork-CI run 49088000580 (`web-app-stalwart#0` compose `standard`, Arch): in both deploy passes the task requested all 18 domains of the host at `[fd53:73a7:1db0::10]`, each answered `404` from the default server, and `unanswered` stayed empty. In the `legacy` run 49087996254 the task did not run.
- [x] A domain whose IPv6 probe fails gets no AAAA record, and the deploy reports it. One unanswered domain withholds every AAAA record, see decision 9. `tests/integration/roles/sys-svc-dns/test_ipv6_probe.py` runs the task file through `ansible-playbook` against a `::1` server that leaves one Host unanswered: the play names that domain with its error, and `NETWORK_AAAA_PUBLISHED` renders false; once every domain answers, nothing is reported and it renders true. The records follow that gate: `tests/unit/python/group_vars/test_aaaa_enabled.py`.

### Role audit

- [x] Every `meta/networks.yml` declares `ipv6.state`, and a schema check fails on a missing or unknown state. All 133 start as `pending`; `tests/lint/ansible/roles/meta/test_ipv6_audit.py` runs `schema_errors` of `utils/networks/audit.py` over every file.
- [x] A schema check fails on `unsupported` without `ipv6.issue` and `ipv6.pr`. Both must be upstream issue and pull request URLs (GitHub, GitLab or Gitea forms), so swapped links fail too: `tests/unit/python/utils/networks/test_audit.py`.
- [x] A schema check fails on an `ipv6.workaround` that is not an `infinito-nexus/core` issue URL. `workaround` is a non-empty list, one issue per workaround.
- [x] A make target prints the audit report: every role, its state or "no network surface", and its open lint findings. `make network-ipv6-audit`; a role with network code but no `meta/networks.yml` prints as `undeclared` (20 today, see the declared-state criterion below).
- [x] The static lint fails on a `verified` role with a literal `0.0.0.0` or `127.0.0.1` bind in its templates or vars. Every `0.0.0.0` that is not part of a range counts; `127.0.0.1` counts on a line with a `bind` or `listen` key and not as a URL host, so client connects stay out. The CI runtime probe catches what this heuristic misses.
- [x] The static lint fails on a `verified` role with an IPv4-only allowlist or an `ipv6=off` resolver. An allowlist line counts as IPv4-only when it holds an IPv4 range or `networks.local.subnet` and no IPv6 range on the same line.
- [x] `lookup('bind_any', …)` renders one wildcard, one wildcard per family (`families=True`; with a port, nginx `listen` targets: the bare port, then `[::]:<port>`) or the software's every-family token (`all_families`), each following the role's network, and with `always=True` the IPv6 wildcard in every flavor: `tests/unit/python/plugins/lookup/test_bind_any.py`.
- [x] On a dual-stack network every listener of a `verified` role serves both families, and `legacy` renders its binds byte for byte as on `main`. Fork-CI run 48972004520 (`standard`, Debian and Arch): every socket of Matomo and OpenBao listens on `[::]` and accepts IPv4, see the runtime probe criterion below. Run 48980698122 deployed `web-app-openbao#0` in `legacy` from `main` at `18fb836c31` on Arch and then migrated to this branch: the render of `openbao.hcl`, whose listener now reads `bind_any`, reported `ok`, every play ended `failed=0`, and the parity check found 0 unexplained lines in 13 changed files.
- [x] The CI runtime probe fails when a container of a `verified` role has a listening socket without an IPv6 twin, or when a port it serves to IPv6 clients refuses an IPv4 connect. `cli.meta.ci.ipv6.listeners` reads each dual-stack container's sockets, and `cli.meta.ci.ipv6.reachability` connects over IPv4 to every port the container serves to IPv6 clients; both refusals are covered by their unit tests. Fork-CI run 48972004520, `web-app-openbao#0` compose `standard` on Debian and on Arch: `0 IPv4 listeners without an IPv6 twin` over `matomo [::]:80`, `openbao [::]:8200, [::]:8201` and `prometheus [::]:9090`, then `ipv4 -> matomo:80 via 10.192.31.2 ok`, `ipv4 -> openbao:8200` and `:8201 via 10.192.222.2 ok`, `ipv4 -> prometheus:9090 via 10.192.222.3 ok`, `10 probes, 0 failed` in both jobs.
- [x] Every role whose code binds, listens, resolves or filters by address has a declared state, including host-level roles. The 20 roles that hold such code without a network of their own carry a `meta/networks.yml` with only the `ipv6` block, and `test_ipv6_audit.py` fails on any role the audit reports as `undeclared`. All 20 were applications already, so the file adds `networks.ipv6` and nothing reads it but the audit.
- [ ] The audit report lists no `pending` role.
- [ ] Every `unsupported` role links its upstream issue and its upstream pull request.
- [ ] Every IPv6 workaround in a role is listed as `ipv6.workaround` with an open `infinito-nexus/core` issue.

### Dual-stack networks

- [x] `daemon.json` in `standard` adds the Docker /52 to `default-address-pools` with `size: 64` and sets `ip6tables` to `true`.
- [x] In `standard`, IPv6 forwarding is enabled after reading the current values, and a SLAAC uplink gets `accept_ra=2`. `tasks/utils/network/ipv6_forwarding.yml` reports the values it found before it changes them. Fork-CI run 48901239171, on Debian and on Arch, reported `all=0 default=0, uplink eth0 accept_ra=1` on the first pass, changed `accept_ra` and then `forwarding` for `all` and `default`, and the second pass reported `all=1 default=1, uplink eth0 accept_ra=2`.
- [x] In `standard`, a `verified` role's network renders `enable_ipv6: true` and its /64 next to its IPv4 subnet. `utils/networks/dual_stack.py` decides the /64 once; the compose render, `lookup('role_subnets', …)` and the `container network create` of a pre-created bridge or overlay (`docker_subnet_args`: `--ipv6` and both `--subnet` flags) all read it, and `legacy` keeps the IPv4 argv unchanged. Fork-CI run 48632537566, `web-app-matomo` in `standard` on Debian, rendered Matomo's network as `10.192.31.0/24` next to `fd3f:6fa1:8374:1f::/64`, and the Matomo container held `fd3f:6fa1:8374:1f::2`.
- [x] A shared network stays IPv4 only while its provider or any attached consumer is not `verified`. Every application that can attach as a consumer in the deployment mode counts, deployed or not, so a consumer deployed later cannot meet a network that is already dual-stack: `tests/unit/python/utils/networks/test_dual_stack.py`.
- [x] One resolver variable with `ipv6=` following the flavor replaces the `ipv6=off` lines in the webserver core and the package cache. Both render `ipv6={{ NETWORK_RESOLVER_IPV6 }}`; the dev stack, whose networks are IPv4 only, renders the cache frontend with `off`. `tests/lint/ansible/jinja/test_resolver_ipv6_follows_flavor.py` fails on a literal `ipv6=on` or `ipv6=off` in any template or vars file.
- [x] Unbound listens on `::` as well, lists the exact /64s next to the IPv4 subnets in its access rules, and sets `do-ip6: yes` in `standard`. The interfaces come from `lookup('bind_any', …, families=True)` and the /64 from `lookup('role_subnets', …)`, so both follow Unbound's network, which stays IPv4 only until Unbound and Mailu are `verified`; an IPv4 network renders the lines of `main`: `tests/unit/python/roles/svc-dns-unbound/test_unbound_conf.py`.
- [x] The Tor egress guard's IPv6 sets admit loopback only while Tor and its dnsmasq listen on IPv4 alone. `TransPort`, `DNSPort`, `SocksPort` and the onion `listen-address` bind IPv4 addresses, and `.onion` names map into the IPv4 virtual network, so a dual-stack container reaches Tor over its IPv4 address and role /64s in the IPv6 sets would admit sources that reach no listener. `test_the_ipv6_sets_admit_loopback_only_while_tor_listens_on_ipv4` in `tests/unit/python/roles/svc-net-tor/test_guarded_ports.py` fails once a listener gains an IPv6 address or the IPv6 set gains more than loopback.
- [x] Trusted-proxy lists contain no `fc00::/7` and no `fe80::/10` entry. Every role's trusted-proxy setting reads `NETWORK_TRUSTED_PROXY_CIDRS` or `lookup('proxy_hops', …)`; `tests/unit/python/group_vars/test_trusted_proxy_cidrs.py` renders the former in both flavors and fails on an IPv6 entry wider than a /64, and the latter takes its IPv6 entries from `lookup('role_subnets', …)`, which appends only the exact /64 of a dual-stack network.
- [x] In a DinD `standard` run, a Debian-based client reaches its `verified` provider over IPv6. `cli.meta.ci.ipv6.reachability` connects from a Debian Python on each dual-stack network to every container's name and fails unless the connected address lies in the network's /64. Fork-CI run 48901239171, on Debian and on Arch: `glibc -> matomo:80 via fd03:dd06:d18f:1f::2 ok`, and on the OpenBao network `openbao:8200` and `prometheus:9090` over their ULAs, `0 failed` in all four jobs.
- [x] In a DinD `standard` run, an Alpine-based client reaches its `verified` provider over IPv4. The same probe connects from an Alpine Python and fails unless the connected address lies in the network's IPv4 subnet. Fork-CI run 48901239171: `musl -> matomo:80 via 10.192.31.2 ok`, `musl -> openbao:8200 via 10.192.222.2 ok`, `0 failed` in all four jobs.
- [x] An unpublished port of a dual-stack container cannot be reached over its ULA from another host, even with an injected route. `cli.meta.ci.ipv6.isolation` routes each dual-stack /64 via the infinito container from a container on the runner's own Docker and connects to each dual-stack container's lowest port without an IPv6 publish, with a connect from the infinito container and a connect to the network's gateway as controls. Fork-CI run 48901239171, on Debian and on Arch: `matomo [fd03:dd06:d18f:1f::2]:80 attack TimeoutError, local ok, gateway [fd03:dd06:d18f:1f::1]:80 ok: isolated`, and the same for `openbao:8200` and `prometheus:9090`, `0 failed` in all four jobs.
- [ ] Every role's tests pass in both flavors.

### Mail

- [ ] Stalwart and Mailu publish their public ports on both the IPv4 and the IPv6 address in `standard`.
- [x] Mailu delivers over IPv4 only in `standard`. `/overrides/postfix.master` adds `-o inet_protocols=ipv4` to the `smtp` and `relay` transports, the form the Postfix documentation gives for receiving on both families and delivering over IPv4; `smtp_address_preference = ipv4` only orders the addresses, and the same documentation calls it unsafe. No production facts check runs for Mailu, so it refuses the operator flag `MAIL_OUTBOUND_IPV6`, and `legacy`, where no container holds an IPv6 route, renders an empty override: `TestOutboundIpv4Pin` in `tests/unit/python/roles/web-app-mailu/test_ipv6_mail.py`.
- [x] Stalwart's outbound IP strategy is IPv4 only until the operator flag is set. In `standard` the deploy sets `ipLookupStrategy` of every MX route to `v4Only` over JMAP and reloads the settings; `MAIL_OUTBOUND_IPV6: true` and `legacy` keep Stalwart's default `v4ThenV6`. The flag requires `MAIL_PRODUCTION_HOST`, so the production facts check backs it: `tests/unit/python/roles/web-app-stalwart/test_mx_strategy.py`. Fork-CI run 49004521922, `web-app-stalwart#0` compose `standard` on Debian: `x:MtaRoute/get` returned the `mx` route with `v4ThenV6`, `x:MtaRoute/set` answered `"updated":{"js302vakadab":null}`, and the settings reload passed.
- [x] Mailu `SUBNET6` carries only Mailu's own /64, taken from `lookup('role_subnets', …)` while Mailu's network is dual-stack, and `RELAYNETS` stays empty; an IPv4 network renders the `SUBNET` line of `main` alone: `TestSubnet6` in `tests/unit/python/roles/web-app-mailu/test_ipv6_mail.py`.
- [x] The production facts check fails when an AAAA address of the mail host has a PTR record naming another host, and, while the operator flag is set, when it has none. Without the flag a missing IPv6 PTR warns, as a missing IPv4 PTR does, because outbound mail leaves over IPv4. IPv6 PTRs are queried under `ip6.arpa`: `tests/unit/python/roles/web-app-stalwart/files/test_production_facts.py`.
- [ ] An external IPv6 client cannot relay mail through Stalwart or Mailu.

### Swarm

- [ ] The spike answers S-2, and its result is recorded in this file.
- [ ] Swarm role overlays render both families.
- [ ] The Swarm edge accepts IPv6 clients by the mechanism S-2 chose.
- [ ] The Swarm ingress guard covers the IPv6 peers.
- [ ] The Swarm fork-CI leg runs the edge probe, the parity check and the runtime probe in `standard`.
- [ ] `--migrate` moves the overlay networks of a swarm that left their subnet; until then it refuses Swarm mode.
- [ ] In `standard`, the swarm lab network carries a ULA /64 next to `INFINITO_SWARM_LAB_SUBNET`, every lab node gets a static IPv6 address below the dynamic pool, and each worktree slot gets its own /64.
- [ ] The swarm inventory's `ip6` is the manager's lab ULA in `standard` and stays `::1` in `legacy`.
- [ ] The CI guard that refuses `ip_flavor=standard` on Swarm rows is removed together with the preflight refusal.

### Development and CI stack

- [x] `INFINITO_IP_FLAVOR=standard` layers `compose/ipv6.override.yml`: the stack bridge gets the ULA /64 `INFINITO_SUBNET6` of `fd53:73a7:1db0::/48` next to its IPv4 subnet, slot N of a worktree, with the dynamic pool `INFINITO_IP_RANGE6` in its upper half, and the container gets `INFINITO_IP6_STACK` below that pool as its address and as `networks.internet.ip6`. `legacy` keeps the bridge IPv4 only and `ip6` at `::1`, and an unknown flavor stops the stack. Compose replaces an overridden `ipam.config` list as a whole, so the override restates the IPv4 entry: `tests/unit/python/cli/administration/deploy/development/test_env_compose_file_args.py`, `tests/unit/python/utils/env/handlers/infinito/test_ip_range.py`, `tests/lint/filesystem/env/test_static_ips_outside_ip_range.py`.
- [x] CoreDNS answers AAAA queries for the deployment domain with `INFINITO_IP6_STACK` in `standard` and keeps NODATA in `legacy`; `scripts/tests/dns.sh` checks both answers in `standard`: `tests/unit/python/cli/administration/deploy/development/test_coredns.py`.
- [x] In nested Docker, the family preflight accepts a ULA `ip6` outside `NETWORK_ULA_PREFIX`. The host-address, default-route, ULA-prefix and Swarm checks stay, and outside nested Docker a ULA `ip6` is refused: `tests/unit/python/utils/preflight/test_families.py`.
- [x] A fork-CI `standard` compose row on Debian passes the family preflight with `INFINITO_IP6_STACK` as `ip6` and deploys green: run 48632537566 `web-app-matomo#0` compose Debian rendered `ip6: fd53:73a7:1db0::10`, and the family check returned ok in both deploy passes, which ended `failed=0`.

### WireGuard

- [x] `overlay: ipv4 | dual` is validated per mesh, like `underlay`: `tests/unit/python/utils/networks/test_mesh_overlay.py`, `tests/unit/python/cli/administration/inventory/mesh/test_inventory.py`.
- [x] A `dual` mesh peer gets an IPv4 and an IPv6 tunnel address, and its `AllowedIPs` carry `/32` and `/128` host routes: `tests/unit/python/cli/administration/inventory/mesh/test_plan.py`, `tests/unit/python/cli/administration/inventory/mesh/test_write.py`, `tests/unit/python/cli/administration/inventory/mesh/test_cli.py`, `tests/unit/python/roles/svc-net-wireguard/test_rendering.py`.
- [x] The IPv6 tunnel pool comes from the deployment /48 and passes the overlap check: the mesh CLI maps each mesh into the `wireguard` /56 of `NETWORK_ULA_PREFIX` and refuses ranges outside it, and the preflight address-plan check holds that /56 disjoint from every other block: `tests/unit/python/cli/administration/inventory/mesh/test_inventory.py`, `tests/unit/python/utils/preflight/test_plan.py`.
- [ ] A hub of a `dual` mesh forwards IPv6 after reading the current forwarding values, with `accept_ra=2` on a SLAAC uplink.
- [ ] A per-mesh nft forward chain allows wg↔wg as the topology allows and drops wg→other interfaces, for both families.
- [x] The MTU gate uses the IPv6 header offset and `ping -6` for IPv6 peers: `tests/unit/python/utils/networks/test_mesh_overlay.py`, `tests/unit/python/roles/svc-net-wireguard/test_rendering.py`.
- [ ] The probe helper adds `/128` routes and uses `ping -6` for IPv6 peers.
- [ ] A `dual-overlay` layout passes in fork CI.
- [ ] In that layout, isolated spokes cannot reach each other or the hub's other networks over either family.

### Default and documentation

- [ ] The inventory CLI writes `standard` and a fresh ULA /48 for new inventories.
- [ ] Existing inventories keep their flavor after an upgrade.
- [ ] The operator documentation covers the flavors, the ULA prefix, the provider's IPv6 security group, the mail PTR and IPv6 admin networks for the Keycloak allowlist.

### Merge gate

- [ ] The spike answers S-1, and its result is recorded in this file.
- [ ] The spike answers S-3, and its result is recorded in this file.
- [ ] The OpenPost open question is answered, and its result is recorded in this file.
- [ ] The four local test suites pass.
- [ ] Fork CI passes on the `legacy` and `standard` legs, on Debian and Arch, on Swarm and on the WireGuard layouts.
- [ ] An external port scan of a staging host shows the open IPv6 TCP and UDP ports are a subset of the open IPv4 ports.
- [ ] The same scan shows the local port band refuses connections on the public IPv6 address.

## Tests

- [x] Unit tests for the index lookup: IPv4 slot, IPv6 slot, longer prefixes inside a slot, block layout, collisions.
- [x] Unit tests for the ULA prefix validation: valid, all-zero, wrong length, not ULA.
- [x] Unit tests for `container_ports`: bracketed IPv6, list of addresses, `legacy` output unchanged. `tests/unit/python/plugins/lookup/test_container_ports.py`: `test_an_ipv6_address_renders_in_brackets`, `test_a_list_of_addresses_renders_one_mapping_per_address`, `test_every_address_gets_every_transport`, `test_an_empty_ipv6_entry_leaves_the_legacy_output_unchanged` and `test_a_list_without_an_address_is_refused`.
- [x] Unit tests for `render.py`: dual-stack for a `verified` role in `standard`, IPv4 only otherwise, shared network gate. `TestRenderSubnet6` in `tests/unit/python/utils/networks/test_render.py` covers the rendering; the gate it renders from is covered by `test_dual_stack.py`.
- [x] Unit tests for the AAAA conditions: flavor, global address, probe result. `tests/unit/python/plugins/filter/test_aaaa_published.py` covers the gate: no global address never publishes, `legacy` publishes whatever the probe, `standard` publishes only after a probe in which every domain answered. `tests/unit/python/group_vars/test_aaaa_published.py` renders `NETWORK_AAAA_PUBLISHED` from `group_vars` under `StrictUndefined` for both flavors, global and non-global addresses and every probe result, and `tests/unit/python/group_vars/test_aaaa_enabled.py` holds the apex, wildcard and Bluesky records to it.
- [x] Unit test for the MCP rate key: IPv6 truncated to /64, IPv4 unchanged. `tests/unit/python/roles/sys-svc-proxy/templates/test_mcp_edge_limits.py`: `test_one_ipv6_64_shares_one_bucket`, `test_neighbouring_ipv6_64s_get_their_own_buckets`, `test_ipv4_keys_stay_the_full_address` and `test_an_ipv4_key_never_collides_with_an_ipv6_one`.
- [x] Lint tests for the audit schema, the bind lint, the public `listen` twin lint and the `192.168.` subnet lint. `tests/lint/ansible/roles/meta/test_ipv6_audit.py` runs the schema over every role and the bind, allowlist and `listen` pair findings over every `verified` role, `tests/unit/python/utils/networks/test_audit.py` covers each finding, and `test_a_literal_subnet_needs_outside_pool` in `tests/lint/ansible/roles/meta/test_role_subnet_pool.py` refuses every literal role subnet, `192.168.` included, that does not set `outside_pool`.
- [ ] Render comparison test: every template in `legacy` against `main`.
- [ ] Fork-CI end-to-end: TURN refusals, Tor guard drop, DinD dual-stack reachability, runtime probe, mail relay refusal, migration from `main`, Swarm leg, WireGuard `dual-overlay`.
