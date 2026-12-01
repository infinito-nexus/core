# 072 - WireGuard IPv6 Underlay

## User Story

As an operator whose hub sits behind a DS-Lite connection with no public IPv4 address, I want `svc-net-wireguard` to carry its tunnels over IPv6 while the addresses inside every mesh stay IPv4, so that spokes reach a hub that is only reachable over IPv6 and every existing IPv4 deployment keeps working exactly as before.

## Acceptance Criteria

- [x] A mesh declaration accepts an optional `underlay: ipv6`; `cli.administration.inventory.mesh` refuses any other value, writes the key into each member's interface entry, and leaves the interface entries of meshes without it unchanged.
- [ ] The underlay family of a mesh is set by its declaration alone and never falls back: a mesh without `underlay: ipv6` dials IPv4 only, a mesh with it dials IPv6 only.
- [ ] On a mesh without `underlay: ipv6`, an endpoint name with an A record is dialled at its IPv4 address exactly as before, even when the name also has an AAAA record, and a name with only an AAAA record, or an IPv6 literal, fails the deploy as before, naming the endpoint and the missing IPv4 address.
- [ ] On a mesh marked `underlay: ipv6`, an endpoint name with only an AAAA record and an IPv6 literal passed as `--endpoint` are dialled at their IPv6 address, and a dual-stack name is dialled at its IPv6 address.
- [ ] On a mesh marked `underlay: ipv6`, an endpoint with no IPv6 address, an IPv4 literal included, fails the deploy before its interface is rendered, naming the endpoint and the missing IPv6 address.
- [ ] Each host resolves the endpoints of its unmarked meshes with `getent ahostsv4` only and those of its marked meshes with `getent ahostsv6` only, so a host without a marked mesh runs no IPv6 lookup.
- [x] An IPv6 endpoint renders as `Endpoint = [<address>]:<port>`; an IPv4 endpoint keeps rendering as `Endpoint = <address>:<port>`.
- [ ] Path MTU discovery probes, for every mesh of a host, the addresses the host dials on it, or the public resolvers of the mesh's family where it dials nobody, so a host that dials over one family and only listens on a mesh of the other probes both.
- [ ] The tunnel MTU subtracts the 80-byte IPv6 tunnel overhead when any probed address is IPv6 and the 60-byte IPv4 overhead otherwise, the hub of a marked mesh included, and the overlay MTU follows the tunnel MTU.
- [ ] A host that dials an IPv6 endpoint it has no IPv6 route to fails before its interface is rendered, naming the endpoint.
- [x] The handshake gate holds every awaited peer to a fresh handshake over an IPv6 underlay exactly as over IPv4.
- [x] Mesh addresses, `AllowedIPs`, hub forwarding and the gate's in-tunnel MTU probe stay IPv4.
- [x] An inventory without `underlay: ipv6` and with IPv4 endpoints renders the same `wg.conf`, the same MTU and the same inventory as before this change, proven by regression tests.
- [ ] The role's CLI test deploys a hub reached over IPv6 by an IPv6 literal and by an AAAA-only name, and a dual-stack hub dialled over IPv4 on one mesh and over IPv6 on another, gates on the handshakes, proves reachability over each mesh and the 80-byte MTU on hub and spokes, and proves the three refused deploys: an AAAA-only name on an unmarked mesh, an IPv4 endpoint on a marked mesh, an IPv6 endpoint without a route; next to the unchanged IPv4 scenarios.
- [ ] The role README documents the IPv6 underlay, the `underlay: ipv6` key, that the family never falls back, and the UDP port the hub must open on IPv6.
- [ ] The resolver, the planner, the rendering and the MTU derivation have unit tests, and the lint, unit, integration and external suites pass.
