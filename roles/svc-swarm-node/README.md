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
- **Classed ports:** A port a role classes under `ports` in its `meta/routes.yml` additionally admits the sources of that access class: `SWARM_ACCESS_PORTS` (filter `swarm_access_ports`) yields one `saddr` set per port and family, and its `accept` renders before the guard `drop`.
  A port without a class admits only the cluster.
  See [Access Classes](../sys-svc-proxy/README.md#access-classes).
- **Onion listener:** OpenResty's onion listener port joins the onion backend drop while `svc-net-tor` is deployed, so only the node itself reaches the port the edge classifies as `tor`; the edge counts only requests arriving on its `docker_gwbridge` address, so overlay peers dialing it directly do not.
  Host-local clients of host-mode ports arrive masqueraded (`userland-proxy` off), which is why the edge classifies onion traffic by this port and never by address.
