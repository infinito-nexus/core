# Docker Swarm

## Description

[Docker Swarm](https://docs.docker.com/engine/swarm/) is Docker's
built-in clustering and container-orchestration mode. It groups multiple
Docker hosts into a single virtual host that can schedule services,
replicate tasks, and route traffic via an internal mesh.

## Overview

This role bootstraps and manages a Docker Swarm cluster across the
hosts in the Ansible group `svc-swarm-node`. The manager is the single
host in `svc-swarm-manager`; every other group member joins as a
worker. Membership is expressed via group membership only, never via
duplicated lists in `group_vars`. Inventory node labels are pushed to
the cluster after the join phase.

## Features

- **Single-manager bootstrap:** Initialises the cluster on the manager
  with the configured advertise address; idempotent on re-runs.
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
- **IPv6 gateway bridge:** In the `standard` flavor every node creates
  `docker_gwbridge` on the first /64 of the Swarm block of
  `NETWORK_ULA_PREFIX` before it enters the swarm, so the services it
  publishes `mode: host` accept IPv6 clients. In `legacy` the node keeps
  Docker's IPv4-only bridge. A node whose existing `docker_gwbridge` holds
  the families of the other flavor fails the deploy; a deploy with
  `--migrate` replaces the bridge in place, see the
  [IPv6 guide](../../docs/administration/configuration/ipv6.md#swarm-).
- **IPv4 control plane:** Nodes join, exchange cluster state and carry overlay
  traffic over IPv4 in every flavor, because the overlays hold no IPv6 and a
  joined node cannot move its addresses.
