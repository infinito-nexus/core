# IPv6 🌐

Infinito.Nexus serves IPv6 next to IPv4 and never instead of it. This page covers what an operator sets and checks to run a host with IPv6.

## Flavors 🔀

`NETWORK_IP_FAMILIES` selects the flavor of a host and is set in its `host_vars`:

| Flavor | Value | Internal networks | Public ports |
|---|---|---|---|
| `standard` | `[ipv6, ipv4]` | IPv4 subnet plus an IPv6 /64 for every role the audit marks `verified` | IPv4 address plus the host's `networks.internet.ip6` |
| `legacy` | `[ipv4]` | IPv4 only | IPv4 address only |

`infinito administration inventory provision` writes `standard` into the host's `host_vars` when it creates a new inventory. An inventory that already exists keeps the value it holds, and a host without the variable runs `legacy`, the value of `group_vars/all`.

A host in `standard` MUST have:

- a global IPv6 address set as `networks.internet.ip6`, assigned to one of its interfaces when the host runs the edge, as every compose host and the Swarm manager do;
- an IPv6 default route;
- a valid `NETWORK_ULA_PREFIX` (see below).

The deploy's pre-flight refuses `standard` when one of them is missing. A site whose routers speak IPv4 only MUST set `NETWORK_IP_FAMILIES: [ipv4]`.

To change the flavor of a running host, set the new value in its `host_vars` and deploy every application once with `--migrate`. A role network holds the IPv6 /64 of its flavor or none, so after a switch every such network has drifted. Without `--migrate` the pre-flight moves only the networks that no container of another application uses, and refuses the deploy when any other one has drifted. The migration stops the stacks on those networks, keeps their volumes and removes the networks, and the deploy recreates them with the families of the new flavor, see [Address Migration](../deploy.md#address-migration-).

## Swarm 🐝

Every node of a swarm in `standard` creates `docker_gwbridge` with an IPv6 /64 of `NETWORK_ULA_PREFIX` before it joins, so the edge's published ports accept IPv6 clients. In `legacy` a node keeps the IPv4-only bridge Docker creates, because Docker hands every container on an overlay network an IPv6 address on a dual-stack `docker_gwbridge`. The deploy stops on a node whose bridge holds the families of the other flavor, such as a node that joined in `legacy` before the swarm moved to `standard`.

To switch a running swarm, set the flavor on every node and deploy every application with `--migrate`, every node of the swarm in the play. Next to the role networks, the migration then:

1. removes the services of every stack, because a container on an overlay network holds an endpoint on `docker_gwbridge`;
2. removes the routing-mesh network `ingress`, whose sandbox holds the last endpoint on the bridge;
3. replaces `docker_gwbridge` on every node whose bridge holds the families of the other flavor, without the node leaving the swarm;
4. creates `ingress` again.

The deploy then starts every stack again; named volumes keep their data. The migration refuses a swarm service outside every stack and a stack the deploy does not start again.

AAAA records are published only for a global `ip6`. In `standard` the deploy first requests every domain of the host over IPv6, and one domain that does not answer withholds every AAAA record of the host.

## Private IPv6 Prefix 🔒

`NETWORK_ULA_PREFIX` is the private RFC 4193 /48 of a deployment, for example `fd3c:9a51:7e02::/48`. Containers reach the outside through NAT and never hold a globally routed address. The inventory CLI generates the prefix once and stores it in the `host_vars` of every host it provisions; a new host of an existing inventory takes the prefix its sibling hosts hold.

- You MUST NOT change the prefix of a deployed host. Every IPv6 /64 of its role networks is derived from it.
- You MUST NOT copy a prefix from another deployment or use `fd00::/48`. The pre-flight refuses `fd00::/48` and any value that is not a valid ULA /48.
- All hosts of one swarm MUST hold the same prefix. The pre-flight refuses a swarm whose hosts disagree.

## Provider Firewall 🧱

A `standard` host serves its public ports on its IPv4 and on its IPv6 address. The IPv6 rules of the provider's firewall or security group MUST open exactly the ports its IPv4 rules open and no other port, so that IPv6 never exposes more than IPv4. Check it from outside after the first `standard` deploy: every open IPv6 TCP and UDP port MUST also be open on IPv4, and the local port band MUST refuse connections on the public IPv6 address.

## Mail PTR 📮

Inbound mail is served on both families. Outbound SMTP leaves over IPv4 in `standard` until the operator sets `MAIL_OUTBOUND_IPV6: true`, because receiving servers reject mail from an IPv6 address whose PTR record does not name the sending host.

- `sys-dns-hetzner-rdns` sets the IPv4 PTR only. You MUST set the PTR of the mail host's IPv6 address at your provider yourself, naming the mail host, before you set the flag.
- `MAIL_OUTBOUND_IPV6: true` requires `MAIL_PRODUCTION_HOST`. The production facts check of `web-app-stalwart` then fails the deploy while an IPv6 address of the mail host has no PTR naming it.
- `web-app-mailu` refuses the flag, because no production facts check backs it there.

## Keycloak Admin Networks 🔑

`services.keycloak.admin.allowed_networks` of `web-app-keycloak` limits the admin console and the admin REST API to the listed source networks, see the [Keycloak README](../../../roles/web-app-keycloak/README.md). In `standard` an administrator whose client prefers IPv6 reaches Keycloak from an IPv6 address, which an IPv4-only list refuses with `403`. You MUST list the IPv6 networks your administrators connect from next to their IPv4 networks:

```yaml
applications:
  web-app-keycloak:
    services:
      keycloak:
        admin:
          allowed_networks:
            - 203.0.113.0/24
            - 2001:db8:4f2a::/48
```
