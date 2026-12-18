# Redis

## Description

This Ansible role provides Redis in two interchangeable shapes, selected per consumer with the `shared` flag (mirroring `svc-db-postgres`):

- **Central** (`enabled: true`, `shared: true`): a Redis stack that many roles share. Every consumer authenticates as the `default` user and keeps its keys under its own prefix `{entity}:`. One host renders the standalone, manager-pinned form; three or more hosts in the `svc-db-redis` inventory group on Swarm render the HA form with Sentinel.
- **Embedded** (`enabled: true`, `shared: false`): a Redis sidecar rendered into the consumer's own compose stack via `templates/service.yml.j2`.

## Overview

The standalone central stack (`templates/compose.yml.j2`) runs `redis:alpine` from flags, with no configuration file and no Sentinel:

- `requirepass` for the `default` user, sourced from the `REDIS_PASSWORD` credential.
- AOF persistence for cached data.
- A `maxmemory` ceiling derived from the service `mem_limit` with an `allkeys-lru` policy.
- A bind on `127.0.0.1:6379` plus the shared cross-stack overlay network for consumers.

A shared consumer resolves its connection via `lookup('engine', 'redis', <consumer>, ...)`, which hands every consumer the `default` user, the `REDIS_PASSWORD` credential and the key prefix `{entity}`. There are no per-consumer ACL users: `sys-svc-engine` provisions no Redis consumer, and the role provisions no ACL user per consumer.

A changed `REDIS_PASSWORD` restarts the standalone engine, and the restart drops every password but the new one while the consumers deployed later in the same pass still hold the old one. `tasks/00_core.yml` therefore reads the password hashes a healthy engine accepts before the restart and adds the replaced ones back after it. Once every server role has redeployed, `tasks/stages/02_server.yml` runs `tasks/utils/rotation/retire.yml` before the end-to-end tests: it leaves only the current password, empties the `ACL LOG` and disconnects every client. After the tests, `tasks/utils/rotation/verify.yml` fails the pass on every authentication Redis refused since then, so a consumer that never picked up the new secret fails loudly even when no test exercises it. The check runs only in the test runtimes, like the end-to-end tests. The HA form renders its ACL users from `infinito.conf` on every run and skips this carry.

The replaced password stays valid for the rest of the server pass. A pass that aborts before the retire, or a deploy that leaves this role out, keeps it valid until a later deploy of this role reaches the retire step: every deploy carries it again, also across its own restart. When a rotation answers a leaked password, retire it by hand as described in `Administration.md`.

## High Availability (alpha)

The HA form is alpha; the role's `lifecycle: beta` in `meta/services.yml` rates the standalone form. It renders when the `svc-db-redis` group lists three or more Swarm nodes:

- One Redis instance per host (`redis-<host-id>`, pinned to that host, volume `redis_data_<host-id>`; the original host keeps `redis_data`).
- One Sentinel per instance host (`redis-sentinel-<host-id>`, same `redis` image, port 26379, `0.1` CPU / `32m` / `64m`), with its own small volume for its rewritable `sentinel.conf`. Settings: quorum 2, `down-after-milliseconds 5000`, `failover-timeout 10000`, `parallel-syncs 1`, `resolve-hostnames yes`, `announce-hostnames yes`. Every instance and Sentinel announces its service name.
- An HAProxy write endpoint that takes over the `redis` service and the `redis-central` alias. Its check logs in as `haproxy-check` and expects `role:master` and `connected_slaves:[1-9]`, so `lookup('engine', 'redis', …)` consumers need no change.

Configuration has two owners:

- `infinito.conf`, rendered by Ansible on every run and delivered as a Swarm secret: the `default`, `sentinel`, `haproxy-check` and `replica` ACL users (replicas authenticate to the master as `replica`, which may only `PSYNC`, `REPLCONF` and `PING`), `maxmemory` (60 % of `mem_limit`, against 80 % in the standalone form, `allkeys-lru`), RDB and AOF, `min-replicas-to-write 1` and `min-replicas-max-lag 10`.
- `/data/redis.conf`, seeded only when absent with an `include` of the file above. Sentinel's `replicaof` rewrites persist there. On every start the wrapper drops any line the include owns, so `CONFIG REWRITE` cannot freeze an old password or limit into it.

The start-up wrapper (`files/shell/ha_start.sh`) asks the Sentinels for the current master and takes the majority answer. If another instance is master, it starts as that instance's replica; if no Sentinel answers, it keeps the role in its configuration file. A fresh non-bootstrap instance is seeded as a replica of the bootstrap instance (the original host).

Instances keep running as the image's default user, like the standalone form, so that the legacy volume is adopted without a change of ownership. Sentinels run as `redis` with a read-only root filesystem, no Docker socket and no extra capabilities. Every Sentinel sets `requirepass` to the `sentinel` user's password (`REDIS_SENTINEL_PASSWORD`, delivered as a Docker secret), so clients, peers and Ansible authenticate; the scripts pass it through `REDISCLI_AUTH`, never argv.

Networks: the application-facing overlay with the `redis-central` alias is joined only by HAProxy. Instances, Sentinels and HAProxy share the stack-scoped, encrypted `internal` overlay (`meta/networks.yml` `internal.subnet`). No port is published.

Sizing: an instance reserves 128 MiB (limit 512 MiB), a Sentinel 32 MiB (limit 64 MiB), HAProxy 64 MiB (limit 128 MiB). The per-node arithmetic for all engines is in the `svc-db-postgres` README.

### Failover target

| Engine | Tier | One node lost | Partitioned old master |
|---|---|---|---|
| Redis | best-effort | target: lost acknowledged writes span at most 10 s (not guaranteed) | stops writing after `min-replicas-max-lag` 10 s |

The 10 s figure is a target, not a guarantee. Replication is asynchronous, and `min-replicas-max-lag` only checks how recently a replica acknowledged the replication stream, not whether it has copied a given write ([upstream `redis.conf`](https://github.com/redis/redis/blob/unstable/redis.conf): "does not GUARANTEE"). The failover suite measures the span from the recorded acknowledgement timestamps of the lost writes and fails above 10 s.

Writes also stop while no replica is connected. Redis is not backed up, in either form.

### Runbooks

- **Migrating from standalone:** add the hosts to the `svc-db-redis` group and re-run. The original host's instance starts in HA form on the legacy `redis_data` volume with its data in place, its configuration seeded from today's flags, and the other instances resync from it. Expect a short write outage.
- **Rolling upgrade:** a change to an instance's or Sentinel's image, command, environment, resources, placement, secrets, configs or bind mounts is rolled by the deploy: before the stack deploy, `sys-svc-compose` compares each rendered spec with the running one and moves the changed Sentinels, then the changed replicas, to their rendered spec one at a time (each converged and healthy before the next), runs `SENTINEL FAILOVER redis`, waits until `SENTINEL get-master-addr-by-name redis` names another instance, then moves the old master. For a restart-requiring change to another part of the spec follow the same order by hand, with `REDISCLI_AUTH` set to the Sentinel password.
- **Losing a host:** the remaining Sentinels promote a replica within about 11 s. Replace the host by listing a new one in the group and re-running; it starts empty and does a full resync. Run `SENTINEL RESET redis` on every Sentinel after forgetting a node.
- **Who is master:** `REDISCLI_AUTH=<sentinel password> redis-cli -h redis-sentinel-<host-id> -p 26379 SENTINEL get-master-addr-by-name redis`.

The embedded snippet (`templates/service.yml.j2`) keeps the previous single-host behaviour: an unauthenticated in-memory Redis attached to the consumer stack's default network. Its `maxmemory` is 80 % of the consumer's `services.redis.mem_limit`; a consumer that declares none gets 80 % of the limit its container inherits, at most 80 % of this role's own `mem_limit`.

## Features

- **Central or embedded** selected per consumer via `services.redis.shared`.
- **Sentinel HA (alpha)** three instances and three Sentinels behind an HAProxy write endpoint on Swarm.
- **Key prefixes** one prefix per consumer, `{entity}:`, on the shared `default` user.
- **Rotation without a crash loop** the replaced password stays accepted until every server role has redeployed.
- **Node-local state** on-disk state stays node-local (never on NFS) in swarm.
- **Built-in healthcheck** authenticated `redis-cli ping`.

## Further Resources

- [Official Redis Docker image on Docker Hub](https://hub.docker.com/_/redis)
- [Redis ACL documentation](https://redis.io/docs/latest/operate/oss_and_stack/management/security/acl/)
- [Docker Compose reference](https://docs.docker.com/compose/compose-file/)
