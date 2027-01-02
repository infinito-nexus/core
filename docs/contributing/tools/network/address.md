# `cli contributing network address suggest` 🌐

This page documents the contract of the `cli contributing network address suggest` helper and the rules contributors MUST follow when calling it.

Primary file:

- [__main__.py](../../../../cli/contributing/network/address/suggest/__main__.py)

## Purpose 🎯

`cli contributing network address suggest` proposes the next free role network index(es) based on the live role tree.
An index is assigned once and never changes. It selects one `/24` slot of `NETWORK_ROLE_INDEX_POOL` (`10.192.0.0/12`, 4096 slots) and one `/64` of the deployment's role `/52`.
A deployment whose LAN overlaps the pool moves every role network at once by setting `NETWORK_ROLE_INDEX_POOL` in the host_vars of each of its hosts; preflight refuses a swarm whose hosts set different pools.

## Inputs 🔧

| Flag          | Required | Description                                                                                  |
|---------------|:--------:|----------------------------------------------------------------------------------------------|
| `--clients N` | yes      | Minimum number of usable client IPs the role's IPv4 network MUST hold, at most 254.          |
| `--count K`   | yes      | How many free indexes to return.                                                             |

### Counting `--clients` for a swarm role 🐝

A swarm overlay spends one VIP per service, one address per task and one load-balancer attachment per node, and a service without explicit `replicas` runs one task per host of the role.
`--clients` MUST cover that sum on the target swarm plus room for rolling updates and reschedules, not the container count of a compose deploy.
[test_role_subnet_swarm_capacity.py](../../../../tests/lint/ansible/roles/meta/test_role_subnet_swarm_capacity.py) fails every swarm role whose subnet holds fewer addresses than [swarm_capacity.py](../../../../utils/networks/swarm_capacity.py) computes as a lower bound: one VIP and its replicas per literally enabled `meta/services.yml` entry with `mem_limit`, plus one attachment per host, on the swarm lab of `default.env` (the manager plus one node per `INFINITO_SWARM_WRK<N>_NAME`; one host for a role placed on the manager).

## Behaviour 🧮

1. Translate `--clients N` to the longest prefix that fits inside one slot (≤14 → `/28`, ≤30 → `/27`, ≤62 → `/26`, ≤126 → `/25`, ≤254 → `/24`).
2. Walk every `roles/*/meta/networks.yml` and collect the occupied `networks.local.index` values.
3. Propose the lowest free indexes, gap-first.
4. Exit non-zero when `--clients` exceeds one slot or fewer than `--count` indexes are free.

## Output 📤

- __stdout__ prints one `index: N` line per suggestion, followed by `prefixlen: P` when the network is smaller than its slot.
- __stderr__ prints the client count, the prefix and the number of slots.

## Examples 💡

Suggest two free indexes for full `/24` networks:

```bash
cli contributing network address suggest --clients 254 --count 2
```

Suggest one index for a `/28` network (14 clients):

```bash
cli contributing network address suggest --clients 14 --count 1
```

## Determinism 🧪

Given the same on-disk role layout and the same arguments, the helper produces identical output.

## Related Pages 📚

- [port.md](port.md) is the sibling helper for host-bound ports.
- [layout.md](../../design/role/services/layout.md) describes the per-role `networks.local` shape.
