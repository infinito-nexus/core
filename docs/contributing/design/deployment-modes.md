# Deployment Modes 🚢

Infinito.Nexus supports more than one backend for rendering and running an
application role's containers. This page documents the abstraction that
keeps per-role declarations identical across backends so adding a new
backend is additive, not a rewrite.

## Trajectory

```
compose → swarm → kubernetes
```

- **compose** is the default. Single host, local docker volumes, no
  cluster awareness. Every role works in this mode unchanged.
- **swarm** (v1) applies to the whole inventory once the group `svc-swarm-node` holds more than one host.
  Adds: multi-host cluster, overlay networks, NFS-backed shared
  volumes, rolling updates, placement constraints.
- **kubernetes** (future) is reserved as a third render backend
  consuming the same per-role inputs.

Adding `kubernetes` MUST be additive — a new render path that consumes
the same per-role declarations (`replicas`, `update_order`, `placement`,
volumes, networks). It MUST NOT require touching every role.

## Mode selection trigger

The trigger is the **number of hosts** in the inventory group `svc-swarm-node`.
Every host of the inventory resolves the same mode, whether it is in the group or not.

| Hosts in `svc-swarm-node` | Resolved `DEPLOYMENT_MODE` |
| ------------------------- | -------------------------- |
| none or one               | `compose`                  |
| more than one             | `swarm`                    |

`DEPLOYMENT_MODE` is defined in [18_swarm.yml](../../../group_vars/all/18_swarm.yml) as `{{ 'swarm' if (groups['svc-swarm-node'] | default([]) | length) > 1 else 'compose' }}`.
With a single host in the group, the role `svc-swarm-node` initialises no cluster.

Refinements:

- **Per-role opt-OUT** in a swarm: a role MAY set `compose_mode_force: compose` in its `vars/main.yml` to stay on the compose path. `DEPLOYMENT_MODE` stays `swarm`; the role's effective mode is `compose_mode` in the [defaults of sys-svc-compose](../../../roles/sys-svc-compose/defaults/main.yml).
- **Per-role opt-IN** without a swarm: not possible. `compose_mode_force: swarm` creates no cluster, because `svc-swarm-node` initialises one only when `DEPLOYMENT_MODE` is `swarm`.

## Manager identification

The managers are the hosts in the group `svc-swarm-manager`, and each of them MUST also be in `svc-swarm-node`.
The first host of `svc-swarm-manager` initialises the cluster, and every further one joins it as a manager.
Workers are derived as `svc-swarm-node − svc-swarm-manager`, without a duplicated list in `group_vars`.

In a swarm, the role `svc-swarm-node` fails the deploy before any node initialises or joins the cluster when no host is in `svc-swarm-manager` or a manager is missing from `svc-swarm-node`.
The inventory validator checks neither.
`infinito administration inventory mesh` refuses an inventory with more than one manager, because the manager is the hub of every WireGuard mesh.

## Reverse proxy under swarm

[svc-prx-openresty](../../../roles/svc-prx-openresty/) remains the
reverse proxy in BOTH modes.
Under swarm it is rendered as a Swarm service pinned to a manager node via `deploy.placement.constraints: node.role == manager`.

This decision is **load-bearing**: openresty owns the
`sys-front-inj-*` Lua body-rewriting pipeline (CSP-meta stripping,
Matomo / CSS / JavaScript / Dashboard / Logout snippet injection).
Migrating to Traefik in v1 would silently drop that pipeline — it has
no equivalent in Traefik without a non-trivial Yaegi-plugin port.
Traefik migration is tracked as a Future Extension once edge-HA
becomes worth the porting effort.

Under swarm, openresty reaches an app by its name on the overlay network and resolves that name at request time.
An app whose role stays on the compose path or sets `networks.local.force_bridge` is reached at a local port of the host instead.

## Volume model

Storage backing is derived from the role's placement, not declared per
volume. An unpinned role's volumes are rendered onto the shared export; a
`placement: manager` role keeps them node-local.

| Mode    | `storage.backend` | Role placement | Rendered as                              |
| ------- | ----------------- | -------------- | ---------------------------------------- |
| compose | any               | any            | local docker volume (today's shape)      |
| swarm   | `nfs`             | unpinned       | bind to a directory on the NFS mount     |
| swarm   | `nfs`             | `manager`      | local docker volume, node-local          |
| swarm   | `local`           | any            | local docker volume, node-local          |

A volume whose payload cannot tolerate NFS semantics opts out with
`nfs: false` plus a justification, which keeps engine state local without
pinning the whole role. The deploy MUST NOT silently lose data on
reschedule.

State that several replicas would write to the same file needs more than node-local storage: pair `nfs: false` with a single replica or a manager pin, or externalise the state into a database.
In roles that declare no database service, the `embedded-state-on-nfs` lint rejects such state on NFS; it does not check the replicas of an `nfs: false` volume.

## Network model

Under swarm, the own network of a role is created as `driver: overlay` with `attachable: true` instead of `driver: bridge`, unless the role stays on the compose path or sets `networks.local.force_bridge`.
Cross-node service-to-service traffic depends on overlay networks, because bridge networks are node-local.

Overlay-network encryption (`driver_opts: { encrypted: "true" }`) is ON by default for east-west traffic confidentiality.
`swarm.network.encryption: false` does not turn it off: the overlays then carry `encrypted: "false"`, and Docker encrypts whenever [the option is present](../../../roles/sys-svc-compose/tasks/utils/network/README.md).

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
| Edge proxy            | openresty pinned to a manager                 | Traefik / multi-replica edge HA           |
| NFS for databases     | None for the central `svc-db-*` (pinned)      | Per-engine NFS-tuning requirement         |
| Volume migration      | Greenfield                                    | Automated migration                       |
| LB strategy           | Docker's default per service                  | Weighted / sticky / active healthchecks   |
| Kubernetes backend    | Out of scope                                  | Third render backend (additive)           |

## See also

- [svc-swarm-node](../../../roles/svc-swarm-node/)
- [svc-storage-nfs-server](../../../roles/svc-storage-nfs-server/)
- [svc-storage-nfs-client](../../../roles/svc-storage-nfs-client/)
- [svc-prx-openresty](../../../roles/svc-prx-openresty/)
