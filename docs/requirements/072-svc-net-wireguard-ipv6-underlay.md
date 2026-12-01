# 072 - WireGuard IPv6 Underlay

## User Story

As an operator whose hub sits behind a DS-Lite connection with no public IPv4 address, I want `svc-net-wireguard` to carry its tunnels over IPv6 while the addresses inside every mesh stay IPv4, so that spokes reach a hub that is only reachable over IPv6 and every existing IPv4 deployment keeps working exactly as before.

## Acceptance Criteria

- [x] A mesh declaration accepts an optional `underlay: ipv6`; `cli.administration.inventory.mesh` refuses any other value, writes the key into each member's interface entry, and leaves the interface entries of meshes without it unchanged.
- [ ] On a mesh without `underlay: ipv6`, an endpoint name with an A record is dialled at its IPv4 address exactly as before, even when the name also has an AAAA record.
- [ ] An endpoint name with an AAAA record and no A record is dialled at its IPv6 address instead of failing the deploy.
- [ ] An IPv6 literal passed as `--endpoint` is dialled at that address instead of failing the deploy.
- [ ] On a mesh marked `underlay: ipv6`, a dual-stack endpoint name is dialled at its IPv6 address, and at its IPv4 address only when it has no AAAA record.
- [x] An IPv6 endpoint renders as `Endpoint = [<address>]:<port>`; an IPv4 endpoint keeps rendering as `Endpoint = <address>:<port>`.
- [ ] Path MTU discovery probes the address family the tunnel travels: a dialling host probes the addresses it dials, a listener with nothing to dial probes public IPv4 resolvers for a mesh without `underlay: ipv6` and public IPv6 resolvers for a mesh with it.
- [x] The tunnel MTU subtracts the 80-byte IPv6 tunnel overhead when the path was measured against an IPv6 address and the 60-byte IPv4 overhead otherwise, and the overlay MTU follows the tunnel MTU.
- [ ] A host that dials an IPv6 endpoint it has no IPv6 route to fails before its interface is rendered, naming the endpoint.
- [ ] The handshake gate holds every awaited peer to a fresh handshake over an IPv6 underlay exactly as over IPv4.
- [x] Mesh addresses, `AllowedIPs`, hub forwarding and the gate's in-tunnel MTU probe stay IPv4.
- [x] An inventory without `underlay: ipv6` and with IPv4 endpoints renders the same `wg.conf`, the same MTU and the same inventory as before this change, proven by regression tests.
- [ ] The role's CLI test deploys a hub reached over IPv6 by an IPv6 literal and by an AAAA-only name, gates on its handshakes and proves reachability over the mesh, next to the unchanged IPv4 scenarios.
- [x] The role README documents the IPv6 underlay, the `underlay: ipv6` key and the UDP port the hub must open on IPv6.
- [ ] The resolver, the planner, the rendering and the MTU derivation have unit tests, and the lint, unit, integration and external suites pass.
