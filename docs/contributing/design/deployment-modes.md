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
- **swarm** (v1) is opt-in per host via Ansible group membership.
  Adds: multi-host cluster, overlay networks, NFS-backed shared
  volumes, rolling updates, placement constraints.
- **kubernetes** (in development) translates the rendered compose file of a role into Kubernetes objects with [render.py](../../../utils/kubernetes/render.py).

The `kubernetes` mode MUST stay additive: it consumes the same per-role declarations (`replicas`, `update_order`, `placement`, volumes, networks) and MUST NOT need a second definition of a role.

## Mode selection trigger

The trigger is **the groups of the inventory**, not a per-role flag.
One inventory runs one mode; the first matching row wins.

| The inventory has                                      | Resolved `DEPLOYMENT_MODE` |
| ------------------------------------------------------ | -------------------------- |
| a host in `svc-k3s-member` or in `svc-k8s-api`         | `kubernetes`               |
| more than one host in `svc-swarm-node`                 | `swarm`                    |
| anything else                                          | `compose`                  |

`DEPLOYMENT_MODE` is defined at a single point of truth in [18_swarm.yml](../../../group_vars/all/18_swarm.yml).
The inventory validator refuses an inventory that names Swarm and Kubernetes groups together.

Refinements:

- **Per-role opt-OUT** on a swarm host: a role MAY override
  `DEPLOYMENT_MODE: compose` in its `vars/main.yml` to stay on the
  compose path even when the host is in `svc-swarm-node`. Role vars
  win over `group_vars/all` by Ansible precedence.
- **Per-role opt-IN** on a non-swarm host: explicitly rejected. Swarm
  mode is exclusively triggered by group membership. The per-role
  `DEPLOYMENT_MODE` override only opts OUT on a swarm host, never opts
  IN on a non-swarm host.
- **Per-role opt-IN** under Kubernetes: a role with a compose stack runs there only when its `meta/services.yml` declares `modes.kubernetes.enabled: true`.
  The inventory validator refuses every other one.
- **Per-role opt-OUT** under Kubernetes: a role without a stack runs on the servers of a cluster unless it declares `modes.kubernetes.enabled: false`.
  The inventory validator refuses that role, and a CI row leaves it out.
- **Own cluster only** under Kubernetes: a role that declares `modes.kubernetes.own_cluster: true` runs on the cluster of [svc-k3s-member](../../../roles/svc-k3s-member/), not on that of a customer.
  The inventory validator refuses it next to a host of [svc-k8s-api](../../../roles/svc-k8s-api/).

**Kubernetes has a backup role of its own.**
[svc-bkp-volume-2-local](../../../roles/svc-bkp-volume-2-local/) copies the volumes of a container engine and does not see the volumes and databases of a cluster, so it opts out.
[svc-bkp-kubernetes-2-local](../../../roles/svc-bkp-kubernetes-2-local/) saves them, as [Backup and Restore on Kubernetes](kubernetes-backup.md) describes.
It is a draft: an installation whose restore nobody has tried MUST NOT hold data that has no other copy.

## Kubernetes cluster

| Group | Hosts |
| ----- | ----- |
| `svc-k3s-member` | every server of a cluster that [svc-k3s-member](../../../roles/svc-k3s-member/) installs |
| `svc-k3s-server` | the control servers among them: 1 host, or an odd number of at least 3 |
| `svc-k8s-api` | the one host that talks to a cluster which already exists |

`STACK_HOST` is the host of `svc-k8s-api`, or the first control server.

### Rights of a pod

No pod runs as root without a written exception.
The backend drops every capability but the one named below, forbids a rise of rights and mounts the root file system read-only.
What it cannot know stands in the role's `meta/services.yml`, below the service:

```yaml
<service>:
  rights:
    user: "1000:1000"
    writable:
      - /tmp
    filled:
      - /etc/nginx
    empty:
      - /data
```

| Key | Meaning |
| --- | ------- |
| `user` | The numbers of user and group. Leave it out where the compose file already names a `user` other than root. |
| `writable` | Folders of the image the service writes to. Each one starts empty with every pod, and hides what the image holds there. Use a volume for data that has to stay. |
| `filled` | Folders the service writes to and reads files of its image from. Each new pod gets a copy of what the image holds there, with the mode the folder has in the image. The user has to be able to read it. |
| `empty` | Volumes that start without the files of the image. A step of the pod fills every other new volume from the image, and it needs a shell there. Name a volume here only when the image has no shell and holds no file at that path. |
| `account.name` | The service account the pod calls the API of the cluster with. The role creates it with its rights before its first pod. Leave `account` out, and the pod gets no token. Only the own cluster takes such a role. |
| `account.reason` | What the pod asks the API of the cluster for. Only the owner of the project allows an account, and `ALLOWED` in [test_service_rights.py](../../../tests/lint/ansible/roles/test_service_rights.py) names every service that has one. |
| `exception.reason` | Why the service cannot run without root. Only the owner of the project allows an exception, and the same list names it. |

Compose and Swarm do not read these keys.
A `runtime` in the compose file becomes the RuntimeClass of the pod. The backend refuses a runtime the cluster does not offer, so a pod never falls back to the ordinary one.
A database, Redis, object store or login proxy that comes into a role from the shared template takes `user`, `writable`, `filled` and `empty` from the role that provides it.
An exception gives the namespace the level `baseline` and an admission policy that lets only this service run as root.
A service may still use a port below 1024, and it can read the files the deploy wrote.
A service that runs as root by exception needs `NET_BIND_SERVICE` below `cap_add` or `net.ipv4.ip_unprivileged_port_start` below `sysctls` for such a port, and the deploy refuses it otherwise.

A program whose file carries the capability `NET_BIND_SERVICE`, such as Caddy, does not start in a container that dropped it.
Its service names `cap_add: [NET_BIND_SERVICE]` in the compose file, for Kubernetes alone where the image does not need it elsewhere.
The level `restricted` allows this capability to every user, and the process does not get it.
The backend refuses every other capability of a service that does not run as root.

### Volumes of a pod

A service that mounts a volume of the class `replicated` runs as one pod.
An update ends the old pod before the new one starts, so two versions never write to one volume.

Several services of a role MAY mount one volume.
The backend then keeps their pods on one server and lets the first of them fill an empty volume while the others wait.
The image of each needs the program `flock` for that; a pod whose image has none stops before the app starts and says so.
After the loss of a server such a group starts elsewhere only once the lost server is marked as out of service or its pods are deleted.

The backend refuses such a group and names the reason when:

| Reason | What helps |
| ------ | ---------- |
| A service of the group has more than one replica or one per server. | One replica, or a volume of the class `shared`. |
| Two services write to the volume as different users. | The same `rights.user` for both, or a mount with `:ro` for the one that only reads. |
| A pod hands the volume to another group. | The same group in `rights.user`. |

### Input of a command in a pod

`kubectl exec -i` can lose the last bytes of an input that ends at once, and still reports success.
`container exec -i` therefore sends the input as lines of base64, tells the pod where it ends and keeps the connection open until the command has ended.
Keep to `container exec -i` in a role, and do not call `kubectl exec -i` directly.
`lookup('database', …, 'client')` does so as well: it names the pod of the writer by its Service, `<cluster>-rw.svc-db-postgres.svc`, because an operator runs that pod.
Only `exec` reaches such a pod. `restart`, `logs` and `inspect` need a workload of the role.
A program that has to pick the server it asks, as the fault test of PostgreSQL does, sends no input at all. It hands over what the command reads as an argument, which arrives whole or not at all, and which must therefore hold no secret.
The image needs `sh`, `base64` and `sed` for it. Without `-i`, `sh` is enough.
The command gets its input once a block is full or the input has ended. A caller that sends a line and waits for the answer before it sends the next waits forever, so use a terminal for a session.
A service that runs once per server gets the input only after it has ended, because every pod gets all of it.

## Manager identification

Among the hosts in `svc-swarm-node`, the managers are identified
by additional membership in `svc-swarm-manager`. The group holds 1 host,
or an odd number of at least 3 for Raft-quorum HA. Workers are derived as
`svc-swarm-node − svc-swarm-manager` — no duplicated list in
`group_vars`.

Any other manager count fails at inventory-validation time. The first
host in `svc-swarm-manager` is `STACK_HOST`, the only host with
`IS_STACK_HOST`, even when there are several managers.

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

Upstream resolution under swarm goes through the overlay network via
the `tasks.<service>` DNS form, returning every healthy task IP. The
per-app `upstream` block stays under openresty's control, so
HTTP-aware load balancing (`proxy_next_upstream`, future weighting,
future sticky sessions) is uniform across both modes.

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

Under Kubernetes every role runs in a namespace of its own, and a network that a role shares becomes network policies.
The entries of `meta/networks.yml` that name `swarm` apply to Kubernetes too.
A role that nobody uses is closed; a consumer reaches only the services on the shared network, and only on the ports they declare. A port with `x-caller` is open to the one role it names.
An app reaches the internet, but not the servers of the cluster.
In the own cluster of `svc-k3s-member` the first step of every pod waits until these rules are in force, so an app that connects at once is held to them too.
A network that a compose template names by hand has no provider to derive a policy from: when it separates services or carries settings of its own, the deploy stops and names it.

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
| Cluster managers      | Single                                        | Raft-quorum HA (3+)                       |
| Edge proxy            | openresty pinned to manager (single replica)  | Traefik / multi-replica edge HA           |
| CI runner             | GitHub-hosted DinD                            | Self-hosted via `svc-runner` (014)        |
| NFS for databases     | Out of scope (DB stays local + pinned)        | Per-engine NFS-tuning requirement         |
| Secrets               | env-file (existing)                           | `docker secret` (Raft-encrypted)          |
| Volume migration      | Greenfield (manual rsync documented)          | Automated migration                       |
| LB strategy           | Round-robin via `tasks.<service>` upstream    | Weighted / sticky / active healthchecks   |
| Kubernetes backend    | Out of scope                                  | [svc-k3s-member](../../../roles/svc-k3s-member/), in development |

## See also

- [svc-swarm-node](../../../roles/svc-swarm-node/)
- [svc-k3s-member](../../../roles/svc-k3s-member/)
- [svc-storage-nfs-server](../../../roles/svc-storage-nfs-server/)
- [svc-storage-nfs-client](../../../roles/svc-storage-nfs-client/)
- [svc-prx-openresty](../../../roles/svc-prx-openresty/)
- [Database HA on Swarm](database-ha-swarm.md)
