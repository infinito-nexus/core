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
  every plane.
- Tunnels over an IPv4 or an IPv6 underlay, so a hub behind DS-Lite without
  a public IPv4 address stays reachable, while every mesh keeps its IPv4
  addresses.
- A hard gate that fails the deploy before swarm initialises when an awaited
  peer has no handshake from the last 180 seconds, WireGuard's session
  lifetime, or the path will not carry a full-size payload. A spoke
  awaits its hub, a full-mesh member every peer, a named hub every spoke that
  does not roam, and the swarm manager none.
- **Provider egress:** a provider client mode that routes listed Docker networks and Incus bridges through a commercial WireGuard VPN and drops their traffic whenever the tunnel is down, see [Provider Egress](#provider-egress).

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
  it; the hub enables `net.ipv4.ip_forward` and forwards between them. On a
  Docker host whose `FORWARD` policy is `DROP`, accept traffic between the mesh
  interfaces in that chain.
- The hub's deploy waits for every spoke that does not roam, a roaming
  spoke's deploy only for the hub. Deploy the hub first.
- A subnet outside `NETWORK_MESH_POOL` is refused; set the pool in the
  inventory's `group_vars` to a range holding it.
- A spoke keeps an address it already holds. To carry over an address from an
  earlier setup, list it before the first run as
  `networks.interfaces: [{name: wg0, host: <host>, address: <address>}]`.
- A host deployed with its own vault password takes
  `--host-vault-password-file <host>=<file>`, so its private key opens there.
- Inside the tunnel a mesh is IPv4 only. The underlay that carries the tunnel
  is IPv4, or IPv6 for a mesh declared with `underlay: ipv6`, and never
  changes on its own. Each deploy resolves every endpoint a host dials in the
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
  family on another mesh.
  An accepted provider profile adds the IPv4 address its endpoint resolved to.
  One IPv6 target among them makes the host subtract
  80 bytes everywhere.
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

## Provider egress

Besides the meshes, the role can bring up one tunnel to a commercial WireGuard VPN provider and send a chosen set of workloads, the scope, to the internet through it and through nothing else.
The host itself, every other container and the meshes keep their own routes.
A host with a provider and no mesh runs the role; a host with neither is still skipped in Compose and refused elsewhere.

An enabled profile sends all internet traffic and every DNS query of the scope to the provider, a third party that may operate outside the EU.
Where that traffic carries personal data, the operator needs a legal basis for the transfer and, where required, a processing agreement with the provider.

### Profile

The profile is `networks.provider` of this role.
Every role ships it disabled and scoping nothing; every key is required and unknown keys are refused:

```yaml
applications:
  svc-net-wireguard:
    networks:
      provider:
        enabled: true
        address: "10.150.20.30/32"
        public_key: "<provider-public-key>"
        endpoint:
          host: "<provider-endpoint-name>"
          port: 1637
        allowed_ips: ["0.0.0.0/0"]
        dns: ["10.128.0.1"]
        scope:
          roles: []
          bridges:
            - {name: agentbr0, subnet: "192.168.243.0/24"}
        forwards:
          - {port: 51413, protocol: tcp, target: "192.168.243.10", target_port: 51413}
        lan_ports:
          - {port: 8080, protocol: tcp}
        lan_egress:
          - {address: "192.168.1.20", port: 8123, protocol: tcp}
        mesh:
          - {mesh: wg0, host: echoserver, port: 4000, protocol: tcp}
    secrets:
      credentials:
        provider_private_key: "<vault-encrypted>"
        provider_preshared_key: "<vault-encrypted-or-empty>"
```

The two credentials `provider_private_key` and `provider_preshared_key` are 32 bytes of base64 each and empty by default; an empty preshared key renders no `PresharedKey` line, an enabled profile without a private key is refused.
The profile is IPv4 only: an IPv6 address, allowed IP, DNS entry or endpoint is refused, because the provider's IPv6 is not carried.

### Scope

`scope.roles` lists role ids whose Docker network, `networks.local.subnet`, leaves through the provider; `scope.bridges` lists Incus bridges by interface name and IPv4 subnet.
Nothing else is ever scoped, and the whole host never is.
Each scoped role's Docker bridge gets a fixed kernel name derived from its role id, so the killswitch matches it by name before it exists.
A scope subnet with host bits, one overlapping `NETWORK_MESH_POOL` or one outside `NETWORK_INTERNAL_CIDRS` is refused, and so is a bridge name the kernel would not accept.

Scoped roles reach the role-neutral container contract through two group variables, which `sys-svc-container` and the compose network renderer read without knowing this role: `container_dns`, the provider's `dns` list, which becomes the `dns:` of every service of the role, and `container_bridge_name`, the bridge name above.
Both are empty for every other role.

A scoped container joins only its own bridge, never a shared database, cache, LDAP or proxy network and no internal network either, whose host-side gateway the killswitch does not close, and that bridge must keep the scope's bridge name and subnet.
Every other rule is an allowlist as well, kept in `utils/networks/egress_scope.py`: no privileges, namespaces, capabilities, devices or host binds beyond what the role's own data directories, its instance directory and the CA trust files need, and no compose key the rules do not know.
Scoped roles need Docker Engine 28.0 and Compose 2.35.0 or later (`CONTAINER_SCOPE_MIN_VERSIONS`), the first Compose whose `config --no-env-resolution` lists env files instead of reading them.
`sys-svc-compose` renders a scoped role's env and compose files to a staging directory, checks the merged configuration with every profile enabled and writes them to the instance directory only when it passes, so every later `compose up` runs a checked file.
It checks again before every compose up; right after the up, and again on every provider deploy, it checks the running containers the same way and removes the ones that break a rule.
As a second guard, the `container_networks` lookup gives the service's `default` attachment the highest `gw_priority`, the deploy refuses a role scope on Docker Engine older than 28.0, which ignores `gw_priority`, and it fails for a running scoped container whose other network could win its default route.

### Routing

The tunnel is `wg-provider`, rendered to `/etc/wireguard/wg-provider.conf` and run as `wg-quick@wg-provider.service`, enabled for boot and restarted whenever the file changes.
It dials the endpoint at the IPv4 address the deploy resolved and uses the measured tunnel MTU.
Its `allowed_ips` routes go into table `51820` only.
On the way up, `wg-quick` adds the rule `priority 32100 lookup main suppress_prefixlength 0`, so every non-default route of `main` (LAN, Docker and Incus bridges, the meshes) keeps winning, and then one `priority 32101 from <subnet> lookup 51820` per scope subnet.
On the way down it deletes exactly these rules in reverse order, skipping one that is already gone, so a restart after a widened scope does not fail on a subnet the old start never added.
Before it comes up it deletes every rule at priority 32100 and 32101, whatever subnets the rendered file names: a restart after a narrowed scope leaves no rule of a dropped subnet behind, and a start after an unclean stop does not fail on leftovers.
The role owns both priorities.
Only default-route traffic of the scope enters the provider's table.

### Killswitch

The nftables table `infinito_svc_net_wireguard`, loaded by `svc-net-firewall` before the tunnel starts and by `nftables.service` at every boot before any tunnel or container, carries the guarantee instead of the routes.
It matches interfaces by name, so it loads while `wg-provider` does not exist yet:

- Scope traffic is forwarded only into `wg-provider`, within the scope, to a listed mesh destination, to a listed LAN destination or as a reply to a local address; everything else from the scope is dropped.
  When the tunnel is down the scope is offline, not leaking.
  A second rule keys on the interface: a packet entering on a scope bridge with an address outside the scope leaves only into `wg-provider`.
- Before routing, a scope bridge drops every packet whose source lies outside the scope, except a DHCP discover from `0.0.0.0`, and every IPv6 packet, so a spoofed source never makes the host answer or send an ICMP error through the uplink.
- Every DNS packet of the scope, UDP and TCP port 53, to any address but the provider's resolvers is rewritten to the provider's first resolver, which covers Incus instances and clients that query a resolver directly.
  The scope's DNS never depends on the host's resolv.conf.
- Nothing enters the host through the tunnel, and nothing that arrives on a scope bridge reaches the host except DHCP, whatever its source address, so single sign-on through `host-gateway` is closed to a scoped role as well.
  A scoped container may therefore join no other network, an internal one with its host-side gateway included.
- Every forwarded IPv6 packet from or to a scope bridge is dropped, whether IPv6 is enabled or not; other bridges and the host keep their IPv6.

### Allowlists

- `forwards` translates a tunnel port to a target inside the scope; nothing else enters through the tunnel.
  A Docker target needs a fixed address and a published `target_port`, an Incus target a fixed `ipv4.address`.
- `lan_ports` lists the ports a LAN client may open into the scope, matched on the port the client connected to, so a published Docker port counts.
- `lan_egress` lists the LAN services, address, port and protocol, the scope may open; the LAN is closed otherwise, and port 53 is refused.
- `mesh` lists a mesh, a peer of this host on it, a port and a protocol the scope may reach over that mesh; the peer's address is read from this host's own interface.
  The mesh never becomes an internet route for the scope.

Forwards, LAN ports and LAN egress need a scope.

### Refusals

Besides a malformed profile, the deploy refuses an enabled provider in swarm mode, a scope on a host where `svc-net-tor` runs with `services.tor.egress.route: all`, a mesh named `wg-provider`, and a scoped role whose existing Docker network carries another bridge name.
A role is scopable only when its `meta/networks.yml` declares `local.provider_scope: true`, it has a `templates/compose.yml.j2` and no other compose project, none of its files starts a container outside that project, and it provides no `shared_net` overlay.
Its compose project is checked on the rendered configuration before its files reach the instance directory, so before every start whoever runs it, again before the deploy's own up, right after it and on every provider deploy.
Every one of those rendered checks first refuses the role while the loaded killswitch does not list its bridge, so a deploy that skipped this role after a role entered the scope never starts it beside the killswitch.
It fails when the provider peer has no fresh handshake within 24 tries 5 seconds apart.
Setting `enabled: false` on a host that ran the provider stops and disables the unit and removes the tunnel file, the fragment and the table, on a meshless compose host as well.

### Limitations

- The provider's IPv6 is not carried, so a scope has no IPv6 beyond its own bridge.
- A role that enters `scope.roles` after its network exists needs a redeploy, which recreates the network with its bridge name; until then the provider deploy refuses.
- `systemctl stop nftables` flushes the whole ruleset, the killswitch included, until the next deploy or boot loads it again.
- DNS of an Incus bridge is rewritten to the provider, so `<instance>.incus` names do not resolve in the scope; Docker's service discovery keeps working.
- Meshes still come up with `wg-quick up` and return after a reboot only with a redeploy, so mesh entries of the scope work after a reboot only then.
- A provider that changes its endpoint address needs a redeploy.
- Few roles are declared scopable, and a scoped role joins no network but its own bridge, so it cannot use a shared database, cache, LDAP or an internal network.
- A container a scoped role starts outside its compose project through a script or tool the static check cannot read is not checked at all, and in host mode or with its own resolver it leaves beside the killswitch.
- A breaching container can only come from what the write-time and pre-start checks do not see (a file changed outside Ansible, an engine default).
  It runs until the check after the up removes it, up to the up's 30-minute timeout; an up that dies on that timeout is still followed by the check, which removes them before the deploy fails.
  Meanwhile the killswitch covers only what it sends through the scope bridge.
- The final write must match the vetted render byte for byte, so a template that renders differently each time cannot be scoped.
  The CA override is generated after the write and checked only before the up.
- The rendered checks need Docker Engine 28.0 and Compose 2.35.0 or later and fail otherwise.
- A host symlink inside the instance directory that points elsewhere is not recognised, one a container plants in its own data directory included.
- A host whose package cache injects its own CA file into containers binds a path outside the allowlist, so a scoped role there is refused.
- On a cgroup v1 host containers share the host's cgroup namespace by default, and a daemon with `default-ipc-mode: shareable` shares IPC, so a scoped role there is refused.
- Both rendered checks trust `compose config`: a `compose` wrapper that adds files at `up` but not at `config` would escape them, and the check right after the start still catches the result.
- A start that another starter (`playbooks/compose/up.yml`, the `sys-svc-app-control` resume, the `svc-ctl-rpr-container-soft` repair) runs from a checked file gets no check right after it until the next provider deploy.
- A scoped role reaches no service of the host itself.
- When the disable path fails to delete the table, its files are already gone, so the table stays loaded, keeping the scope closed, until a reboot.
- A host that leaves the `svc-net-wireguard` group is not torn down; deploy it with `enabled: false` first.
- Scoped containers keep the provider's `dns:` after leaving the scope until their role is redeployed.
- Image builds and pulls run through the host's Docker daemon, not the tunnel.
- A broken fragment anywhere in `/etc/nftables.d` aborts the whole ruleset at boot, the killswitch included, and nothing makes Docker or `wg-quick` wait for `nftables.service` to succeed.
