# WireGuard

## Description

[WireGuard](https://www.wireguard.com/) is an in-kernel VPN protocol. Peers
authenticate each other with Curve25519 keypairs and exchange encrypted UDP
datagrams, so a tunnel needs no session state, no certificate authority and no
daemon of its own.

## Overview

This role puts WireGuard under a swarm deployment so that swarm control,
overlay and storage traffic never crosses an untunnelled network. It configures
the hub-and-spoke meshes the deployment declares, any number of them, with the
swarm manager as the hub of each. The manager forwards between them, which is
how a worker reaches an NFS export it is not a member of.

Without a swarm manager, as in a Compose deployment spread over several hosts,
the inventory may name a hub in `networks.hub`. That host then plays the
manager's part: it is the hub of every declared mesh and forwards between its
spokes, so laptops and hosts behind NAT reach each other through it. A spoke
marked `networks.roaming: true` has no endpoint in the hub's peer list; it
dials the hub and keeps the path open from its side.

With neither a swarm manager nor a named hub, every declared mesh is a full
mesh. Each member knows the key of every other member and dials it directly,
and nothing forwards between meshes: a host reaches exactly the members of the
meshes it joined.

The meshes are inventory values, and every role ships them empty.
`networks.meshes` of this role declares them in the hub's `host_vars`, or in
the `host_vars` of every member when there is no hub, and `networks.meshes` of
every other role lists the meshes its hosts join. A host that carries no other
role on the mesh joins by listing the mesh name in this role's own
`networks.meshes`; a mapping there declares a mesh, a name joins one. The
development lab declares two, `swarm` and `data`, in
[wireguard.yml](../../inventories/development/wireguard.yml);
[wireguard-three-meshes](../../inventories/examples/wireguard-three-meshes/README.md)
declares three. Consumers read a host's mesh address through
`lookup('mesh_address', <host>)` instead of naming a mesh.

The role plans nothing. Every key, address and peer list is written into the
inventory beforehand by `cli.administration.inventory.mesh`, the one pass that
sees every host at once; this role renders what its own host was handed and
then proves the result. It acts on every host in the `svc-net-wireguard`
group; outside swarm mode a host the mesh CLI gave no mesh is skipped.

## Features

- Any number of hub-and-spoke meshes around one hub, so the planes stay
  separate while remaining mutually reachable.
- A hub named in the inventory for Compose deployments, with roaming spokes
  that dial it with `PersistentKeepalive` and are never waited for.
- Full meshes when the inventory has no hub, each member peered with every
  other and no route between meshes.
- A host may be a spoke of several meshes: it routes the pool through its
  first declared one and only the mesh subnet through the others, so no two
  interfaces claim one route.
- Per-host interfaces rendered from inventory state, with each private key
  vault-encrypted in exactly one host's `host_vars`.
- Forwarding enabled only on the hub, which is the only member with peers in
  every plane, and bounded on every member by an nft chain per mesh that
  drops what the topology does not route, in both families.
- Tunnels over an IPv4 or an IPv6 underlay, so a hub behind DS-Lite without
  a public IPv4 address stays reachable, while every mesh keeps its IPv4
  addresses.
- IPv6 inside the tunnel next to IPv4 for a mesh declared `overlay: dual`,
  addressed from the deployment's ULA prefix.
- A hard gate that fails the deploy before swarm initialises when an awaited
  peer has no handshake from the last 180 seconds, WireGuard's session
  lifetime, or the path will not carry a full-size payload. A spoke
  awaits its hub, a full-mesh member every peer, a named hub every spoke that
  does not roam, and the swarm manager none.

## Administration

The mesh must exist in the inventory before the play runs. Write it once over
every inventory of the deploy, including any sibling file that holds hosts the
cluster inventory does not:

```bash
python3 -m cli.administration.inventory.mesh \
  --inventory /tmp/inv/devices.yml \
  --inventory /tmp/inv/backup.yml \
  --host-vars-dir /tmp/inv/host_vars \
  --vault-password-file /tmp/inv/.password
```

It reads the declarations and memberships from the `host_vars` it writes to,
and records each host's addresses, keys and peers in that host's
`svc-net-wireguard.networks.interfaces`.

Re-running is a no-op. To replace every keypair, add `--rotate`; that rewrites
the whole mesh in one pass, because rotating one member alone partitions it.

### Compose hosts

For Compose hosts the inventory holds no `svc-swarm-manager`, so the writer
plans full meshes. Put the same `svc-net-wireguard.networks.meshes`
declaration into the `host_vars` of every member, list the meshes a host joins
under `networks.meshes` of a role it carries, add the hosts to the
`svc-net-wireguard` group, write the mesh as above and deploy. Each member
listens on the mesh port, so that UDP port must be open between the members.
The role brings the interfaces up and gates on a handshake with every peer;
an application uses the tunnel only where it is pointed at a peer's mesh
address, which `lookup('mesh_address', <host>)` returns.

### Compose hub

When laptops or hosts behind NAT take part, name one reachable host as the hub
instead. Its `host_vars` declare the meshes and name it:

```yaml
applications:
  svc-net-wireguard:
    networks:
      hub: galaxyserver
      meshes:
        - name: wg0
          subnet: 10.0.0.0/24
          listen_port: 51871
```

Every spoke joins through a role it carries or, lacking one, through this
role's own list, and a laptop is marked roaming:

```yaml
applications:
  svc-net-wireguard:
    networks:
      meshes: [wg0]
      roaming: true
```

Write the mesh with the hub's public address as its endpoint:

```bash
python3 -m cli.administration.inventory.mesh \
  --inventory servers.yml \
  --inventory pcs.yml \
  --host-vars-dir host_vars \
  --vault-password-file .password \
  --endpoint galaxyserver=vpn.example.org
```

- Only the hub listens, so only its UDP port must be reachable. Every spoke
  dials it with `PersistentKeepalive = 25` and routes the mesh range through
  it; the hub enables `net.ipv4.ip_forward`, and IPv6 forwarding when one of
  its meshes is `dual`, and forwards between them. On a Docker host whose
  `FORWARD` policy is `DROP`, accept traffic between the mesh interfaces in
  that chain. When the hub forwards before Docker creates its networks,
  Docker leaves that policy at `ACCEPT`, for IPv4 and, on the hub of a `dual`
  mesh, for IPv6. This role bounds only what enters from a mesh, so filter
  traffic between the hub's other interfaces yourself.
- The hub's deploy waits for every spoke that does not roam, a roaming
  spoke's deploy only for the hub. Deploy the hub first.
- A subnet outside `NETWORK_MESH_POOL` is refused; set the pool in the
  inventory's `group_vars` to a range holding it.
- A spoke keeps an address it already holds. To carry over an address from an
  earlier setup, list it before the first run as
  `networks.interfaces: [{name: wg0, host: <host>, address: <address>}]`.
- A host deployed with its own vault password takes
  `--host-vault-password-file <host>=<file>`, so its private key opens there.
- Inside the tunnel a mesh carries IPv4, and IPv6 next to it when declared
  with `overlay: dual`; `overlay: ipv4` or no key keeps it IPv4 only, and any
  other value fails the mesh CLI:

  ```yaml
  applications:
    svc-net-wireguard:
      networks:
        hub: galaxyserver
        meshes:
          - name: wg0
            subnet: 10.100.1.0/24
            listen_port: 51871
            overlay: dual
  ```

  A `dual` mesh takes its IPv6 range from the WireGuard block,
  `<prefix>:2100::/56`, of the deployment's `NETWORK_ULA_PREFIX`, which the
  `host_vars` of every member must hold with one value. The /24 number n of
  `NETWORK_MESH_POOL` becomes the /64 number n of that block, so a member
  holds the same offset in both families and a routed range of k /24s maps to
  the aligned range of k /64s. Two `dual` meshes inside one /24 would share a
  /64, so the CLI refuses them, as it refuses a range outside the pool. Each
  peer's `AllowedIPs` carries a /128 next to its /32, and the hub's carries
  the IPv6 image of the routed range next to the IPv4 one. The hub reads its
  IPv6 forwarding values before it turns forwarding on, and first sets
  `accept_ra=2` on an uplink that takes its address from router
  advertisements, so that uplink keeps its default route. A live interface
  whose addresses changed goes down and up again; any other live interface
  is synced in place.
- Every member renders `/etc/nftables.d/svc-net-wireguard.conf` through
  [svc-net-firewall](../svc-net-firewall/README.md) and loads it before an
  interface comes up; each interface's `PreUp` loads it again, so a manual
  `wg-quick up` never runs without it. Its table
  `infinito_svc_net_wireguard` sends every packet forwarded from a mesh
  interface through that mesh's chain `mesh_<name>`. Replies and
  Docker-published ports return from it. On the hub, so does a spoke's
  tunnel address leaving through a mesh interface toward the ranges its own
  `AllowedIPs` route through the hub, which the mesh CLI writes as the hub's
  `forwards`. Everything else, in either family, is counted and dropped:
  spokes of meshes whose `routed_range` is their own subnet reach neither
  each other's meshes nor anything behind the hub. The table only drops, so
  what it lets through still meets every other `FORWARD` chain of the host.
  `nft list chain inet infinito_svc_net_wireguard mesh_<name>` shows the drop
  counter.
- The underlay that carries the tunnel is IPv4, or IPv6 for a mesh declared
  with `underlay: ipv6`, and never changes on its own. Each deploy resolves every endpoint a host dials in the
  family of its mesh, with `getent ahostsv4` or `getent ahostsv6` on that
  host, writes the address into `Endpoint`, measures the path MTU against it
  and subtracts the tunnel header: 60 bytes over IPv4, 80 over IPv6. An IPv6
  address is written as `[address]:port`. On an interface that is already up,
  the deploy sets that MTU on the live link as well.
- A mesh without an `underlay` key dials IPv4 only, exactly as before IPv6
  support: an endpoint name dials its A record even when it also has an AAAA
  record, and a name with only an AAAA record, or an IPv6 literal passed as
  `--endpoint`, fails the deploy. A host whose meshes are all unmarked runs no
  IPv6 lookup.
- A mesh declared with `underlay: ipv6` dials IPv6 only: an endpoint name
  dials its AAAA record even when it also has an A record, and a name with
  only an A record, or an IPv4 literal passed as `--endpoint`, fails the
  deploy. Use it when the hub has no public IPv4 address, as behind DS-Lite:

  ```yaml
  applications:
    svc-net-wireguard:
      networks:
        hub: nas
        meshes:
          - name: wg0
            subnet: 10.0.0.0/24
            listen_port: 51871
            underlay: ipv6
  ```

  The hub of such a mesh dials nobody on it, so it measures its path MTU
  against the public IPv6 resolvers in `services.wireguard.pmtu_resolvers_ipv6`
  of this role's [meta/services.yml](meta/services.yml), as the hub of an
  unmarked mesh measures against `NETWORK_PUBLIC_DNS_RESOLVERS`. Open the
  hub's UDP port on IPv6. Spokes need IPv6 connectivity of their own to dial
  it.
- A host carries one MTU on every interface. Each of its meshes adds the
  addresses the host dials on it. A mesh it dials nobody on adds the public
  resolvers of its family, unless the host already dials an address of that
  family on another mesh. One IPv6 target among them makes the host subtract
  80 bytes everywhere. The gate then pings every tunnel address of each peer
  the host dials with an unfragmentable overlay-sized packet: `ping -4`
  leaves 28 bytes for the headers, `ping -6` 48.
- An endpoint without an address in its mesh's family, an unreachable
  resolver, or a host with no address of that family fails the deploy before
  the interface is rendered, naming the endpoint and the family; pass the
  peer's address as `--endpoint` instead. A host that dials an IPv6 address
  it has no IPv6 route to fails at the same point. A host with an IPv4
  address but no IPv4 route to the peer fails at the handshake gate. When
  the hub's address changes, redeploy every spoke.

Inspect a live interface on any member:

```bash
wg show <mesh-name>
```

A peer with no recent handshake is either unreachable on the underlay or
carrying a key its peer does not know. The second case means the inventory and
the running interface disagree: re-run the mesh writer and redeploy rather than
editing `/etc/wireguard` by hand, which the next deploy overwrites.
