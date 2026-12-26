# Deployment Modes 🚢

Infinito.Nexus supports more than one backend for rendering and running an
application role's containers. This page documents the abstraction that
keeps per-role declarations identical across backends so adding a new
backend is additive, not a rewrite.

## Trajectory

```
compose → swarm → kubernetes
```

- **compose** is the default.
  Every host on its own, local docker volumes, no cluster awareness.
- **swarm** (v1) applies as soon as the group `svc-swarm-node` holds more than one host.
  Adds: multi-host cluster, overlay networks, shared volumes on NFS when `storage.backend` is `nfs`, rolling updates, placement constraints.
- **kubernetes** (future) is reserved as a third render backend
  consuming the same per-role inputs.

Adding `kubernetes` MUST be additive — a new render path that consumes
the same per-role declarations (`replicas`, `update_order`, `placement`,
volumes, networks). It MUST NOT require touching every role.

## Mode selection trigger

The trigger is the **number of hosts in the inventory group `svc-swarm-node`**, not a per-role flag.

| Hosts in `svc-swarm-node` | Resolved `DEPLOYMENT_MODE` |
| ------------------------- | -------------------------- |
| none or one               | `compose`                  |
| more than one             | `swarm`                    |

[18_swarm.yml](../../../group_vars/all/18_swarm.yml) defines `DEPLOYMENT_MODE` by this count.
The count covers the whole inventory, so every host resolves the same mode, also a host outside the group.
With a single host in the group, the role `svc-swarm-node` bootstraps no cluster and the host deploys with compose.

Refinements:

- **Per-role opt-OUT** of a swarm: a role MAY set `compose_mode_force: compose` in its `vars/main.yml` to stay on the compose path, as [web-app-bigbluebutton](../../../roles/web-app-bigbluebutton/vars/main.yml) does.
  The value wins over `DEPLOYMENT_MODE` for that role.
- **No per-role opt-IN**: `compose_mode_force: swarm` bootstraps no cluster.
  Under `DEPLOYMENT_MODE: compose` the stack of such a role has nowhere to run.

## Manager identification

The cluster managers are the hosts of `svc-swarm-node` that are also in `svc-swarm-manager`.
The first host of `svc-swarm-manager` initialises the cluster, and every further one joins it as a manager.
Every host of `svc-swarm-node` outside `svc-swarm-manager` joins as a worker, so `group_vars` holds no list of workers.

The bootstrap in [svc-swarm-node](../../../roles/svc-swarm-node/) fails when `svc-swarm-manager` is empty or names a host that is missing from `svc-swarm-node`.
The inventory validator finds neither mistake, so the error appears during the deploy.
A deployment that plans WireGuard meshes with `cli.administration.inventory.mesh` MUST NOT have more than one host in `svc-swarm-manager`, because the planner refuses it.

## Reverse proxy under swarm

[svc-prx-openresty](../../../roles/svc-prx-openresty/) remains the
reverse proxy in BOTH modes. Under swarm it is rendered as a Swarm
service pinned to the manager node via
`deploy.placement.constraints: node.role == manager`.

This decision is **load-bearing**: openresty owns the
`sys-front-inj-*` Lua body-rewriting pipeline (CSP-meta stripping,
Matomo / CSS / JavaScript / Dashboard / Logout snippet injection).
Migrating to Traefik in v1 would silently drop that pipeline — it has
no equivalent in Traefik without a non-trivial Yaegi-plugin port.
Traefik migration is tracked as a Future Extension once edge-HA
becomes worth the porting effort.

The upstream of a role deployed as a Swarm stack goes through the overlay network.
openresty resolves the service name, `<entity>:<port>` or `<entity>_<service>:<port>`, at request time.
The name leads to the virtual IP of the Swarm service, which spreads the connections over its tasks.
A role that stays on compose or sets `force_bridge` is reached on its local port instead.

## Volume model

Storage backing is derived from the role's placement, not declared per
volume. An unpinned role's volumes are rendered onto the shared export; a
`placement: manager` role keeps them node-local.

| Mode    | `storage.backend` | Role placement | Rendered as                              |
| ------- | ----------------- | -------------- | ---------------------------------------- |
| compose | any               | any            | local docker volume (today's shape)      |
| swarm   | `nfs`             | unpinned       | NFS driver block (multi-node accessible) |
| swarm   | `nfs`             | `manager`      | local docker volume, node-local          |
| swarm   | `local`           | any            | local docker volume, node-local          |

A volume whose payload cannot tolerate NFS semantics opts out with
`nfs: false` plus a justification, which keeps engine state local without
pinning the whole role. The deploy MUST NOT silently lose data on
reschedule.

State that several replicas would write to the same file needs more than
node-local storage: pair `nfs: false` with a single replica or a manager
pin, or externalise the state into a database. The
`embedded-state-on-nfs` lint enforces this for roles that run no RDBMS of
their own.

## Network model

Under swarm, every per-role `driver: bridge` network is rendered as
`driver: overlay` with `attachable: true`. Cross-node service-to-service
traffic depends on overlay networks — bridge networks are node-local and
would break the mesh.

Overlay-network encryption (`driver_opts: { encrypted: "true" }`) is
ON by default for east-west traffic confidentiality. Disable via
`swarm.network.encryption: false` only for performance-sensitive
deployments with alternative segmentation.

## Configuration blocks

An inventory value of `storage` or `swarm` replaces the whole `group_vars/all` default, so the inventory validator checks every such block in the inventory's `host_vars` and `group_vars` before the playbook starts. A block may set only the keys of its default, each with the type of the default value or a Jinja expression. `storage.backend` is `local` or `nfs`, and an `nfs` backend sets `storage.nfs.server`. A `swarm` block sets `network.encryption`, `registry.host` and `registry.port`; `manager.advertise_addr` may be left out.

## Stack granularity

One `docker stack` per role, consistent with today's
one-compose-project-per-role model. Granular `deploy / update / rm`
per role is preserved. A single global stack across all Infinito
services is explicitly rejected — it would couple update windows
and rollback granularity across unrelated apps.

## v1 scope summary

| Capability            | v1                                            | Future                                    |
| --------------------- | --------------------------------------------- | ----------------------------------------- |
| Cluster managers      | One or more, Raft-quorum HA from three        | -                                         |
| Edge proxy            | openresty pinned to manager (single replica)  | Traefik / multi-replica edge HA           |
| CI runner             | GitHub-hosted DinD                            | Self-hosted via `svc-runner` (014)        |
| NFS for databases     | Out of scope (central DB local + pinned)      | Per-engine NFS-tuning requirement         |
| Secrets               | env-file, `docker secret` where a role asks   | `docker secret` for every role            |
| Volume migration      | Greenfield, no migration steps                | Automated migration                       |
| LB strategy           | Virtual IP of the Swarm service               | Weighted / sticky / active healthchecks   |
| Kubernetes backend    | Out of scope                                  | Third render backend (additive)           |

## See also

- [svc-swarm-node](../../../roles/svc-swarm-node/)
- [svc-storage-nfs-server](../../../roles/svc-storage-nfs-server/)
- [svc-storage-nfs-client](../../../roles/svc-storage-nfs-client/)
- [svc-prx-openresty](../../../roles/svc-prx-openresty/)
