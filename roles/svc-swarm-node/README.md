# Docker Swarm

## Description

[Docker Swarm](https://docs.docker.com/engine/swarm/) is Docker's
built-in clustering and container-orchestration mode. It groups multiple
Docker hosts into a single virtual host that can schedule services,
replicate tasks, and route traffic via an internal mesh.

## Overview

This role bootstraps and manages a Docker Swarm cluster across the
hosts in the Ansible group `svc-swarm-node`. The managers are the hosts
in `svc-swarm-manager` (1 host, or an odd number of at least 3); every
other group member joins as a worker. Membership is expressed via group
membership only, never via duplicated lists in `group_vars`. Inventory
node labels are pushed to the cluster after the join phase.

## Managers and topology

The first host of `svc-swarm-manager` is the bootstrap manager and the
stack host: it initialises the cluster, publishes the join tokens and
runs every task the deploy delegates to "the cluster". The other
managers join with the manager token, and the bootstrap manager then
promotes any listed manager that joined as a worker and checks that
every listed manager is a reachable Raft member. No run ever demotes or
removes a manager; a dead one is forgotten with `make swarm-forget-node`.

The managers form one Raft group. Each holds a full copy of the cluster
state, one of them is the Raft leader, and every change needs a
majority. With 3 managers the cluster keeps scheduling when any one
manager is lost; with 1 it stops until that manager returns. This is
why `svc-swarm-manager` must hold 1 host or an odd number of at least 3.

```mermaid
flowchart TB
    subgraph Raft["Swarm Raft group: every change needs 2 of 3"]
        M1["Manager 1<br/>bootstrap manager + stack host<br/>swarm init, join tokens"]
        M2["Manager 2<br/>joins with the manager token"]
        M3["Manager 3<br/>joins with the manager token"]
    end
    W["Worker(s)<br/>svc-swarm-node minus svc-swarm-manager<br/>join with the worker token"]

    M1 <-->|Raft| M2
    M2 <-->|Raft| M3
    M1 <-->|Raft| M3
    M1 -->|"promote, label, check Raft membership"| M2
    M1 -->|"promote, label, check Raft membership"| M3
    Raft -->|"schedule tasks"| W
```

The database HA form stacks two more quorums onto the same 3 managers
(one etcd member and one instance per engine on each); see the topology
in [Database HA on Swarm](../../docs/contributing/design/database-ha-swarm.md#topology).

The local and CI lab built by `compose/swarm/` mirrors both shapes,
chosen by `INFINITO_SWARM_DB_TOPOLOGY`: `standalone` runs 1 manager and
2 workers, `ha` runs 3 managers and 1 spare worker (the failover
suite's write checker runs there), plus an NFS server and a backup host
in both.

## Features

- **Manager bootstrap:** Initialises the cluster on the first manager
  with the configured advertise address, joins the other managers with
  the manager token; idempotent on re-runs.
- **Auto-derived workers:** `svc-swarm-node - svc-swarm-manager`
  yields the worker set; no separate `worker_nodes` list to drift.
- **Token publishing:** Manager-fetched worker/manager join tokens are
  published as facts to every cluster member.
- **Node labels:** Per-host labels declared via `swarm_node_labels` in
  inventory are applied to the joining node.
- **Mode-selection trigger:** Membership in `svc-swarm-node` resolves
  `DEPLOYMENT_MODE = swarm` for every web-app role on that host.
- **Ingress guard:** An nftables table drops packets from outside the cluster
  to every routing-mesh port no application declares under `ports.public`.
  Loopback, the Docker bridges and the swarm nodes' own addresses stay
  admitted. The table is loaded before a node joins and reloaded on every node
  after the join and after each stack deploy that changes the published ports
  or the swarm nodes.

## Operations

A node that was killed or hard-reset can come back as `Ready` in `docker node ls` while it runs none of the tasks pinned to it, such as its HA database instances. Swarm gives a restarted agent a new session, and the managers drop the old one only after its heartbeats expire; until the new session is dispatched work, the node stays empty. The HA kill-primary drill fails in this state and prints `docker node ls`, the node's `docker info` Swarm block and its Docker journal.

To recover the node:

1. On a manager, confirm the state: `docker node ps <node> --filter desired-state=running` lists the pinned tasks, and `docker node ls` shows the node `Ready` without them running.
2. On the node, check `docker info --format '{{json .Swarm}}'` for `LocalNodeState: active` and an empty `Error` field.
3. Restart the Docker daemon on that node only (`systemctl restart docker`); the agent opens a fresh session and the managers dispatch its tasks again.
4. Watch `docker node ps <node>` until the pinned tasks run, then let the HA engines settle before the next maintenance step.
