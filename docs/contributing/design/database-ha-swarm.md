# Database HA on Swarm 🔱

The central database engines (Postgres, MariaDB, Redis, OpenLDAP) run in one of two forms under Swarm.
This page documents the instance model, the write endpoint, and the lookup contract that the Kubernetes backend reuses.

## Forms

The form is selected only by the number of hosts in the engine's inventory group (for example `svc-db-postgres`):

| Hosts in the group | Form | What renders |
|---|---|---|
| 1 | standalone | One service under the engine's name, no failover tool, no proxy, no etcd. |
| 2 | HA | Allowed, with a warning: there is no drain safety, and losing either host stops writes. |
| 3 or more (odd) | HA | One instance per host, one failover tool per engine, one HAProxy write endpoint, the shared etcd. |

Every engine role's `compose.yml.j2` branches on `lookup('db_instances').form`, so no role keeps a separate HA template.

## Topology

The HA form is claimed only with 3 managers.
In the reference layout, which the failover suite's lab also deploys, every engine group lists the same 3 hosts as `svc-swarm-manager`, and the `svc-dcs-etcd` group is left empty so it defaults to them.
Each manager then carries three independent quorums: the Swarm Raft store, one etcd member and one instance of every engine in HA form.
Losing any one manager keeps a majority in all three, so Swarm still schedules, etcd still grants leases and each engine elects or keeps one writer.
The first manager is the stack host, which runs the deploy's delegated tasks; any instance, on any manager, can be the primary.

```mermaid
flowchart TB
    APP["Application tasks (any node)"]
    HAP["HAProxy write endpoint<br/>2 replicas, at most 1 per node<br/>carries the engine's service name"]

    subgraph M1["Manager 1 (stack host)"]
        R1["Swarm Raft"]
        E1["etcd member"]
        I1["one instance per engine<br/>Postgres + Patroni<br/>MariaDB + elector<br/>OpenLDAP + elector<br/>Redis + Sentinel"]
    end
    subgraph M2["Manager 2"]
        R2["Swarm Raft"]
        E2["etcd member"]
        I2["one instance per engine"]
    end
    subgraph M3["Manager 3"]
        R3["Swarm Raft"]
        E3["etcd member"]
        I3["one instance per engine"]
    end

    APP -->|"engine host name, application overlay"| HAP
    HAP -->|"only to the instance whose health route answers primary or writer"| I1
    HAP -.->|"marked down while not primary"| I2
    HAP -.->|"marked down while not primary"| I3
    R1 <-->|Raft| R2
    R2 <-->|Raft| R3
    R1 <-->|Raft| R3
    E1 <-->|"etcd Raft, TLS"| E2
    E2 <-->|"etcd Raft, TLS"| E3
    E1 <-->|"etcd Raft, TLS"| E3
    I1 -->|"replication, engine overlay"| I2
    I1 -->|"replication, engine overlay"| I3
    I1 -.->|"leader lease (Patroni, electors)"| E1
    I2 -.->|"leader lease"| E2
    I3 -.->|"leader lease"| E3
```

Redis is the exception to the etcd lease: its Sentinels, one per instance host, elect the master by their own quorum.
A Redis instance without data waits at every start for a running master, unless it founds a new cluster, because replicas copy whatever their master holds.
The rule and its limits are in the [svc-db-redis README](../../../roles/svc-db-redis/README.md#high-availability-alpha).
Which instance is primary changes at runtime; the diagram shows manager 1 in that role only as an example.

## Instance model

- `lookup('db_instances', <role>)` returns `{form, instances, warnings}`.
  Each instance carries `host`, `host_id` (the sanitized inventory hostname), `service` and `legacy`.
- Every instance is its own Swarm service `<engine>-<host-id>` with `replicas: 1` and `node.hostname == <hostname>`.
  The `node.role == manager` pin is dropped in HA form, because a replacement task on another manager would start on an empty volume.
- Each instance owns the volume `<engine>_data_<host-id>`.
  The host that already holds the standalone `<engine>_data` volume adopts it, which is how a standalone install migrates.
- Every deploy asks each host of an engine group, and the first manager, which of the two volumes holds data, and stops before its first change when the answers do not fit.
  The deploy stops when two hosts hold data in the standalone volume of one engine, when one host holds data in both volumes, and before it renders an engine with a host that did not answer.
- A standalone engine migrates only when the host it runs on, the first manager, is in the group with its volume, and no other instance holds data. The volumes an earlier HA form or a failed migration left on the other hosts have to be removed first, because an old copy could win over the standalone data.
- The two forms never have one data volume open together. Right before the stack deploy starts a form, the deploy stops every service of the other form and waits until its containers are gone. A deploy that broke off in between starts the standalone service again on its next run, unless an instance already runs on that volume.
- One listed host never starts the standalone form beside the data of an HA instance on that host or on the first manager, never while another instance of MariaDB, Postgres or OpenLDAP is still a service, and never on a volume that Patroni or an OpenLDAP instance configured for itself. The way back is a backup that is restored into the standalone form.
- Only one instance, the founder, may create a new database: the one with the standalone volume, else the first that holds data, else the first host.
  The order of the hosts in the inventory therefore never puts an empty database next to an existing one.
- A MariaDB founder that lost its disk still asks first. It creates a database only when no peer can donate a copy and every other instance said after its question that it is empty.
- A Postgres founder that lost its disk waits until the coordination store answers and leaves the others `POSTGRES_PATRONI_BOOTSTRAP_GRACE_S` seconds to claim the cluster. When one of them runs a database, it clones that one.
- An OpenLDAP founder that lost its disk creates a directory only when a majority of the instances, itself included, answers that it holds none.
- When the coordination store of Postgres was rebuilt empty, the deploy restarts the instance with the newest data first and the others when it leads, before a changed spec restarts any of them. It stops before any restart when two instances do not say how far their data goes, because every acknowledged write is on two instances only.
- A copy or a creation that broke off is marked with `.infinito-ha-partial` in its volume. Such a volume does not count as data.
- A Redis volume that a failover passed by is marked with `.infinito-ha-behind`. It counts as data, but its instance does not lead before it has copied from the current master.
- A MariaDB deploy fills empty instances before it restarts any, and then asks for the volumes a second time. The copy lies in the volume the instance runs on, so the stack has to keep that volume.
- One host leaves the group of MariaDB, Postgres or OpenLDAP per deploy. The deploy stops before its first change to the engine when more running instances would leave, or when the ones that stay with a healthy copy are no majority of the running ones; of two, one has to stay, because it holds every acknowledged write. For OpenLDAP this promises less: its health check passes before the first replication, and one instance alone acknowledges a write. Redis has no such check, because it promises no write.
- A host that does not answer must not fail these questions for every host. Under `run_once` that takes `ignore_errors` beside `ignore_unreachable`.
- Swarm's `update_config` orders tasks inside one service only, so Ansible rolls instances itself: replicas first, then a planned handover, then the old primary, with a pre-change backup before any restart.
- The engine instance names keep the engine word, because baudolo matches containers by it.

## Failover per engine

| Engine | Failover | Coordination |
|---|---|---|
| Postgres | Patroni, synchronous quorum replication | etcd |
| MariaDB | Writer elector in [`roles/sys-svc-engine/files/python/infinito_elector/`](../../../roles/sys-svc-engine/files/python/infinito_elector/elector.py), semi-sync, ranks candidates by `@@gtid_current_pos` | etcd |
| OpenLDAP | Writer elector, multi-provider syncrepl with one writable instance | etcd |
| Redis | Sentinel, one per instance host | Sentinel quorum |

The elector fails closed: on a lost lease or a lost etcd quorum it turns the engine read-only before it releases.

## Write endpoint

In HA form the engine's stack gains one HAProxy service rendered under the engine's service key (`postgres`, `mariadb`, `redis`, `openldap`), with the engine's aliases.
It runs 2 unpinned replicas with `max_replicas_per_node: 1` and routes only to the instance whose health route says it is the primary or writer.
Applications therefore keep the same host name.
Instances, HAProxy and the failover tools talk over an encrypted engine-internal overlay.
Only HAProxy joins the application-facing overlay, and no port is published.
Exposures that forward to the published local port, such as `network.public` (public LDAPS) or Tor reachability, are therefore refused for an engine in HA form by an assert in `roles/sys-svc-compose/tasks/utils/db/ha/prepare.yml`.

## Lookup contract

`lookup('database')` and `lookup('engine')` keep one shape in every mode and form.
Kubernetes implements the same contract with operators instead of HAProxy and etcd.

| Field | Standalone | HA |
|---|---|---|
| `host` | the service name | the write endpoint, which carries the same name |
| `address`, `container` | the service's container | the current primary, resolved at call time through `swarm/resolve/primary.yml` |
| `service_name` | the engine service | raises, because it would name the write endpoint |
| `reach_host` | the published local port | raises, because nothing is published |

Ansible reaches a primary only by exec into it, delegated to the node it runs on.
Every engine declares its primary probe as `ha.primary_probe` in its `meta/services.yml`. Postgres, MariaDB and OpenLDAP declare `http`: they share [`http_primary_probe.sh`](../../../roles/sys-svc-compose/files/shell/resolve/http_primary_probe.sh), which asks the instance's own `ha.endpoint` check (Patroni's `/primary`, the elector's `/writer`) on its `check_port` and `check_path`. Redis asks the Sentinels and ships its own script under `files/shell/primary_probe.sh`.
It is installed as `primary-probe-<engine>` next to `resolve-db-primary`, and `roles/sys-svc-compose/tasks/utils/swarm/resolve/primary.yml` runs it against each instance on its host and requires exactly one to answer.
A role task never treats `container` as a plain name; it uses `address` inside a shell command or `swarm/resolve/primary.yml`, enforced by [test_no_direct_db_container.py](../../../tests/lint/ansible/swarm/test_no_direct_db_container.py).
There is no read endpoint: reads also go to the write endpoint.

## Minimum sizing

- `svc-swarm-manager` holds 1 host or an odd number of at least 3.
- HA is claimed only with 3 managers; two node losses stop writes on purpose.
- Node size and per-node memory reservations are listed under **Sizing** in the [svc-db-postgres HA section](../../../roles/svc-db-postgres/README.md#high-availability-on-swarm-alpha).

## Role documentation

- [svc-db-postgres](../../../roles/svc-db-postgres/README.md)
- [svc-db-mariadb](../../../roles/svc-db-mariadb/README.md)
- [svc-db-redis](../../../roles/svc-db-redis/README.md)
- [svc-db-openldap](../../../roles/svc-db-openldap/README.md)
- [svc-dcs-etcd](../../../roles/svc-dcs-etcd/README.md)
- [svc-swarm-node](../../../roles/svc-swarm-node/README.md)
- [svc-bkp-volume-2-local](../../../roles/svc-bkp-volume-2-local/README.md)
- [Deployment Modes](deployment-modes.md)
