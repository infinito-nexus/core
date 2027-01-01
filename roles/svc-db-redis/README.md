# Redis

## Description

This Ansible role provides Redis in two interchangeable shapes, selected per consumer with the `shared` flag (mirroring `svc-db-postgres`):

- **Central** (`enabled: true`, `shared: true`): a Redis stack that many roles share. Every consumer authenticates as the `default` user and keeps its keys under its own prefix `{entity}:`. One host renders the standalone, manager-pinned form; three or more hosts in the `svc-db-redis` inventory group on Swarm render the HA form with Sentinel. Kubernetes always runs three instances, see [below](#high-availability-on-kubernetes).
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

- One Redis instance per host (`redis-<host-id>`, pinned to that host, volume `redis_data_<host-id>`; a host that already holds data in `redis_data` keeps that volume).
- One Sentinel per instance host (`redis-sentinel-<host-id>`, same `redis` image, port 26379, `0.1` CPU / `32m` / `64m`), with its own small volume `redis_sentinel_<host-id>` for its rewritable `sentinel.conf` (`redis_sentinel` on the host that keeps `redis_data`). Settings: quorum 2, `down-after-milliseconds 5000`, `failover-timeout 10000`, `parallel-syncs 1`, `resolve-hostnames yes`, `announce-hostnames yes`. Every instance and Sentinel announces its service name.
- An HAProxy write endpoint that takes over the `redis` service and the `redis-central` alias. Its check logs in as `haproxy-check` and expects `role:master` and `connected_slaves:[1-9]`, so `lookup('engine', 'redis', …)` consumers need no change.

Configuration has two owners:

- `infinito.conf`, rendered by Ansible on every run and delivered as a Swarm secret: the `default`, `sentinel`, `haproxy-check` and `replica` ACL users (replicas authenticate to the master as `replica`, which may only `PSYNC`, `REPLCONF` and `PING`), `maxmemory` (60 % of `mem_limit`, against 80 % in the standalone form, `allkeys-lru`), RDB and AOF, `min-replicas-to-write 1` and `min-replicas-max-lag 10`.
- `/data/redis.conf`, seeded only when absent with an `include` of the file above. Sentinel's `replicaof` rewrites persist there. On every start the wrapper drops any line the include owns and any `replica-priority`, so `CONFIG REWRITE` cannot freeze an old password, limit or priority into it.

The start-up wrapper (`files/shell/ha_start.sh`) asks the Sentinels for the current master and takes the most frequent answer. Only the instances of the group count. If another instance is master, it starts as that instance's replica; if no Sentinel answers, an instance that holds data keeps the role in its configuration file. A fresh configuration file is seeded with the master the Sentinels name, else with the bootstrap instance (the host that already holds data, else the first host of the group).

Replicas copy whatever their master holds, and Sentinel also promotes a replica that never copied anything. For the wrapper, an instance holds data when its volume has append-only files (AOF) and no file `.infinito-ha-partial`; a `dump.rdb` alone does not count. An instance without data goes through the masters that the Sentinels name, the most frequent first, and starts Redis only in two cases:

- **A named master is running.** The instance starts as its replica. It does not follow a master that fewer Sentinels name than the instance itself.
- **It founds a new cluster.** Every Sentinel names the instance itself and remembers no replica, no other instance answers, and its volume has no `dump.rdb`. The instance starts as an empty master.

In every other case it waits, keeps its port closed and writes nothing to its volume, because the deploy takes a non-empty file in it for data. It asks the other instances without a password: a refusal already shows that they run. The Sentinels can then promote a replica after `down-after-milliseconds`.

Append-only files exist as soon as Redis runs, also before the first copy is complete. An instance that starts as an empty replica therefore marks its volume with `.infinito-ha-partial` and runs with `replica-priority 0`: the Sentinels do not promote it, and after a restart it counts as empty. The wrapper removes the mark and sets the priority to 100 once the copy is in the append-only files. That is later than the moment in which the link to the master comes up.

One limit is left. The Sentinels lose their memory when all their volumes are empty or when they are reset. They then name the bootstrap instance, or after a reset the last master. If that instance is empty and no other instance answers, it looks like a new cluster, even when another host holds data.

Instances keep running as the image's default user, like the standalone form, so that an instance can use the volume `redis_data` of that form without a change of ownership. Sentinels run as `redis` with a read-only root filesystem, no Docker socket and no extra capabilities. Every Sentinel sets `requirepass` to the `sentinel` user's password (`REDIS_SENTINEL_PASSWORD`, delivered as a Docker secret), so clients, peers and Ansible authenticate; the scripts pass it through `REDISCLI_AUTH`, never argv.

Networks: the application-facing overlay with the `redis-central` alias is joined only by HAProxy. Instances, Sentinels and HAProxy share the stack-scoped, encrypted `internal` overlay (`meta/networks.yml` `internal.subnet`). No port is published.

Sizing: an instance reserves 128 MiB (limit 512 MiB), a Sentinel 32 MiB (limit 64 MiB), HAProxy 64 MiB (limit 128 MiB). The per-node arithmetic for all engines is in the `svc-db-postgres` README.

### Failover target

| Engine | Tier | One node lost | Partitioned old master |
|---|---|---|---|
| Redis | best-effort | target: lost acknowledged writes reach back at most 10 s (not guaranteed) | stops writing after `min-replicas-max-lag` 10 s |

The 10 s figure is a target, not a guarantee. Replication is asynchronous, and `min-replicas-max-lag` only checks how recently a replica acknowledged the replication stream, not whether it has copied a given write ([upstream `redis.conf`](https://github.com/redis/redis/blob/unstable/redis.conf): "does not GUARANTEE"). The failover suite measures from the recorded acknowledgement timestamps how far the loss reaches back: from each lost write to the start of the next outage, a write gap above 2 s, or to the end of the run when no outage follows. It fails above 10 s, also when a single old write is missing.

Writes also stop while no replica is connected. Redis is not backed up, in either form: a full disaster, the loss of all instances and their volumes, loses everything in it. The consumers start again with an empty Redis. If the Sentinel volumes are still there, the instances wait first: follow [Every instance lost its data](#every-instance-lost-its-data).

### Runbooks

- **Migrating from standalone:** add the hosts to the `svc-db-redis` group and re-run. The original host's instance starts in HA form on the volume `redis_data` with its data in place and with the settings of `infinito.conf`, and the other instances resync from it. Expect a short write outage. Until the other instances have a complete copy, the `redis_data` volume is the only place that holds the data. A restart of the original host's instance only delays the copy, because the Sentinels promote no instance without a complete one. On each of the other hosts run `container exec "$(resolve-container-id redis redis-<host-id>)" ls -A /data`: the copy there is complete when the list has `appendonlydir` and no `.infinito-ha-partial`. An empty list means that the instance still waits. A deploy that changes Redis before that can stop with `NOGOODSLAVE`; re-run it when the copies are complete.
- **Rolling upgrade:** a change to an instance's or Sentinel's image, command, environment, resources, placement, secrets, configs or bind mounts is rolled by the deploy: before the stack deploy, `sys-svc-compose` compares each rendered spec with the running one and moves the changed Sentinels, then the changed replicas, to their rendered spec one at a time (each converged and healthy before the next), waits until every replica that may lead follows the master again (after five minutes for one replica it stops and leaves the lead where it is), waits 11 more seconds, runs `SENTINEL FAILOVER redis`, waits until `SENTINEL get-master-addr-by-name redis` names another instance, then moves the old master. For a restart-requiring change to another part of the spec follow the same order by hand, and send `SENTINEL FAILOVER redis` to one Sentinel as in **Who is master**. You MUST NOT shorten the wait: the Sentinels read only every 10 seconds which replicas may lead, and before that they could promote one that has just come back without data.
- **Rotating a password:** change it in the inventory and re-run. Before the roll, the deploy makes every running instance accept the new passwords beside the current ones, so that a replica that already restarted keeps following a master that has not. The restart of the roll then drops the old ones. Consumers log in again only once their own role has redeployed.
- **Losing a host:** the remaining Sentinels promote a replica within about 11 s. Replace the host by listing a new one in the group and re-running; it starts empty and does a full resync. The inventory check wants an odd number of hosts in the group, so put the new host in the place of the lost one in the same change. Check that no remaining instance waits (see [An instance keeps waiting](#an-instance-keeps-waiting)). Then forget the lost node with `make swarm-forget-node host=<name> inventory=<file>` (see [`svc-swarm-manager`](../svc-swarm-manager/README.md#forgetting-a-lost-node)). It also resets the remaining Sentinels, but only when all of them name the same master and that instance runs as master with a complete copy. It resets one Sentinel after the other and waits each time until this one knows the replicas and the other Sentinels again. The name of the master is not enough: a Sentinel gives it at once, but reads the replicas only every 10 seconds. So no `SENTINEL RESET` by hand is needed.
- **`make swarm-forget-node` stops at Redis:** look for the cause in [An instance keeps waiting](#an-instance-keeps-waiting) first. The task `Refuse unless one running master holds the data` has changed nothing when it stops before `Remove the lost node from Swarm`: run the command again when one master runs. The task `Wait until this Sentinel has its memory back` has reset one Sentinel, and the next ones still know the replicas. After `Remove the lost node from Swarm` the command cannot run a second time. When one master runs again, remove the member of the lost host from etcd with `etcdctl member remove`, if it had one, and re-run the deploy if it has not run with the new group yet. That deploy restarts the Sentinels one after the other, and each of them forgets the hosts that the inventory no longer lists. No test covers this way yet.
- **Losing the data volume of one instance:** nothing to do while its host runs. The instance waits for a running master and copies the data from it. If the whole host is gone, follow **Losing a host**.
- **The health gate fails during a migration:** remove the added hosts from the group and re-run; the engine returns to the standalone form on the volume `redis_data`. Before you list them again, remove `redis_data_<host-id>` on the added hosts. There is no backup to go back to: what the volume does not hold is lost. No test covers this way back yet.
- **Two or four hosts:** the deploy refuses them, because an even number of Sentinels cannot outvote a lost one. List one more node of the swarm. Without a third node keep one host: list only the first host of `svc-swarm-manager`, stop the instances with `container service scale --detach=false redis_redis-<host-id>=0`, remove the volume `redis_data_<host-id>` on each host and re-run. Redis then starts empty, unless that host still holds its data in `redis_data`: sessions end, and caches fill again. No test covers this way yet.
- **Who is master:** the Sentinels answer only inside the network of the stack. On the host of any Sentinel open a shell in its container with `container exec -it "$(resolve-container-id redis redis-sentinel-<host-id>)" sh`. There `export REDISCLI_AUTH="$(cat "$SENTINEL_PASSWORD_FILE")"` hands the Sentinel password to `redis-cli` without showing it. Then `redis-cli -h redis-sentinel-<host-id> -p 26379 SENTINEL get-master-addr-by-name redis` prints the service name and the port of the master. This shell reaches every Sentinel.

#### An instance keeps waiting

`container service logs --tail 50 redis_redis-<host-id>` on a manager says `waiting for the Sentinels`, and the container does not become healthy. A deploy then stops with a message that names `redis_redis-<host-id>`, for example `not converged`. Until the instance runs, you MUST NOT run `SENTINEL RESET`, even if a stopped deploy suggests it, and you MUST NOT remove a Sentinel volume. The Sentinels would forget the replicas and could not promote one of them. `make swarm-forget-node` refuses to run until then. After more than ten minutes of waiting, allow four minutes once the cause is gone: the health check then runs only every two minutes, and the other instances find a new master only when it is healthy.

Run every `container service` and `container stack` command on a manager, and every `container exec` command on the host of that instance. Look for the cause:

- **A host is down:** a failover needs more than half of the Sentinels and an instance that holds the data. Bring the host back. If the last host with the data is gone for good, follow [Every instance lost its data](#every-instance-lost-its-data).
- **All Sentinels were stopped:** wait two minutes after their start, because each of them first asks the others for the current master. If the instance still waits then, go on with the next entry.
- **More than half of the Sentinels run, but one logs `no-good-slave`:** this Sentinel led the election and found no replica it may promote. Read the log of every Sentinel with `container service logs --tail 50 redis_redis-sentinel-<host-id>`, because not each of them writes this line. Most often the replicas had been without their master for more than about 50 seconds (ten times `down-after-milliseconds`). That happens after a stop of all Sentinels. It also happens when a Sentinel lost its volume while the master was away: it knows no replica, so each election it leads fails, and the next one starts 20 seconds later. Take the instances that do not wait and have neither `.infinito-ha-partial` nor `.infinito-ha-behind` in their volume, and restart the one with the highest `slave_repl_offset` (step 1 of **The Sentinels forgot the replicas** shows it): `container service update --force redis_redis-<host-id>`. The limit of 50 seconds does not apply to it after that. If every instance that does not wait has one of the two marks in its volume, go on with the next entries.
- **An instance missed the last failover:** its log says `this instance does not lead before it has copied the newer writes`, and its volume has `.infinito-ha-behind`. It was the master or followed an older one, and it lacks what was written after the failover. The mark goes away by itself as soon as it has copied from the current master, so bring back that master or an instance without a mark. Only when both are gone for good, give these writes up: `container exec "$(resolve-container-id redis redis-<host-id>)" rm /data/.infinito-ha-behind`. The Sentinels then promote the instance.
- **Every volume with append-only files has `.infinito-ha-partial` too:** the Sentinels promote none of these instances. First bring back every host that is down, unless it is gone for good, because its data can be newer. The mark also stays when the master leaves right after the first copy, so a marked volume can hold a complete copy. Run `container exec "$(resolve-container-id redis redis-<host-id>)" ls -l /data/appendonlydir` on the host of each instance. Redis writes the file `*.base.rdb` in one step: with about 90 bytes it holds nothing, a larger one holds a complete copy. An instance that runs can still be writing it, so look a second time after a minute. Choose the instance with a larger file, the newest if there are several, remove its mark with `container exec "$(resolve-container-id redis redis-<host-id>)" rm /data/.infinito-ha-partial` and restart it with `container service update --force redis_redis-<host-id>`. The Sentinels then promote it, and the others copy its data. If no file is larger, run `container exec "$(resolve-container-id redis redis-<host-id>)" ls -l /data` for each instance that waits: a `dump.rdb` well above 90 bytes is a complete copy, and the six steps of **The log names a `dump.rdb`** bring it back. If an instance runs with a small file but its `DBSIZE` is not 0, it cannot write its copy to the disk: do not restart it, and look for the reason in its log. If none of this holds, follow [Every instance lost its data](#every-instance-lost-its-data).
- **The Sentinels forgot the replicas:** all their volumes were lost, or they were reset while the master waited. No Sentinel logs `no-good-slave`, and `SENTINEL REPLICAS redis`, sent as in **Who is master**, prints `(empty array)`. The other instances run with the data, but the Sentinels do not know them. If a host is down, bring it back first, because it can hold newer data. If it stays away, do not start it before step 5 is done: its Sentinel remembers the master of before and would make the others copy its old data. Make one of the instances the master:
  1. On the host of each instance that does not wait and has neither `.infinito-ha-partial` nor `.infinito-ha-behind` in its volume run `container exec "$(resolve-container-id redis redis-<host-id>)" sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" exec redis-cli INFO replication'`. Choose the instance with the highest `slave_repl_offset`. After a restart an instance shows 1, even when it holds all data. If each of them shows 1, compare `DBSIZE` instead of `INFO replication`. Then run the same command on the chosen instance with `REPLICAOF NO ONE`.
  2. In the shell of **Who is master** run for every Sentinel `redis-cli -h redis-sentinel-<host-id> -p 26379 SENTINEL REMOVE redis` and then `redis-cli -h redis-sentinel-<host-id> -p 26379 SENTINEL MONITOR redis redis-<chosen-host-id> 6379 2`. Each command answers `OK`.
  3. Restart every Sentinel with `container service update --force redis_redis-sentinel-<host-id>`. It keeps the new master and restores its other settings.
  4. Restart every other instance that does not wait with `container service update --force redis_redis-<host-id>`.
  5. In the shell of **Who is master** run `redis-cli -h redis-sentinel-<host-id> -p 26379 SENTINEL FAILOVER redis` for one Sentinel. While it answers `NOGOODSLAVE`, no other instance has a complete copy yet: wait and repeat it. Then wait until every Sentinel names another master. Step 2 made the Sentinels forget how many failovers there were, and this one gives them the highest number again, so that a host that comes back later follows them.
- **The log names a `dump.rdb`:** this is the cause only when the Sentinels name the waiting instance itself (see **Who is master**) and no other instance runs. Otherwise look for another cause in this list and keep the file, because it can be the last copy. Redis does not read the snapshot in this file while append-only files are on. If the snapshot is worthless, run `container exec "$(resolve-container-id redis redis-<host-id>)" rm /data/dump.rdb` on the host of the instance, and the instance goes on by itself. To keep its content, let a second Redis on that host turn it into append-only files. On that host `container inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$(resolve-container-id redis redis-<host-id>)"` prints `<volume>`. On a manager `container service inspect --format '{{.Spec.TaskTemplate.ContainerSpec.Image}}' redis_redis-<host-id>` prints `<image>`.
  1. `container run --detach --rm --network none --name redis-import --volume <volume>:/data <image> redis-server --appendonly no`
  2. `container exec redis-import redis-cli CONFIG SET appendonly yes`
  3. Wait until `container exec redis-import redis-cli INFO persistence` shows `aof_rewrite_in_progress:0` and `aof_last_bgrewrite_status:ok`.
  4. `container exec redis-import rm -f /data/.infinito-ha-partial`
  5. `container exec redis-import redis-cli SHUTDOWN`
  6. On a manager restart the instance with `container service update --force redis_redis-<host-id>`.
- **A first install lacks a Sentinel:** the first instance starts only when every Sentinel answers. Start the host of the missing Sentinel. To install on other hosts instead, run `container stack rm redis`, change the group and re-run. Without the first command the deploy stops, because it waits until the changed instances are healthy. No test covers this way yet.

#### Every instance lost its data

All instances wait or have only an unfinished copy, because the Sentinels still remember a cluster with replicas. These steps start an empty Redis and cannot be undone. No test covers this way yet.

1. Check that no data is left. On the host of each instance run `container exec "$(resolve-container-id redis redis-<host-id>)" ls -A /data` and `container exec "$(resolve-container-id redis redis-<host-id>)" redis-cli PING`. An instance that waits answers the second one with `Connection refused`, one that runs with `NOAUTH`. The log is no proof, because `waiting for the Sentinels` stays in it after Redis has started.
   - The list has `.infinito-ha-partial`: the volume can still hold a complete copy. Follow **Every volume with append-only files has `.infinito-ha-partial` too** first, also for a `dump.rdb` beside the mark. If it holds none, note the name of the volume, which the command in **The log names a `dump.rdb`** prints as `<volume>`.
   - The list has a `dump.rdb`, but no `.infinito-ha-partial`, and the instance waits: the file can be the last copy. Follow **The log names a `dump.rdb`** first.
   - Any other instance that runs, or a host that is down, can still hold all data. Go on only when no such instance runs and every host that is down is gone for good.
2. On a manager run `container stack rm redis`. It stops all instances and Sentinels and keeps their volumes. If it says that the network `redis` is in use, other services are still connected to it, and that does no harm.
3. On each host `container volume ls --quiet --filter name=redis_sentinel` lists the Sentinel volumes. Remove each of them with `container volume rm <name>`. If a volume is in use, wait until the containers are gone and repeat the command. Remove each volume you noted in step 1 as well, because no new cluster starts beside the `dump.rdb` in it.
4. Re-run. If a host is gone for good, put a new host in its place in the group and run `make swarm-forget-node` as in **Losing a host** instead. It runs the deploy as well.

### Embedded form

The embedded snippet (`templates/service.yml.j2`) is a form for one host: an unauthenticated in-memory Redis attached to the consumer stack's default network. Its `maxmemory` is 80 % of the consumer's `services.redis.mem_limit`; a consumer that declares none gets 80 % of the limit its container inherits, at most 80 % of this role's own `mem_limit`.

## High availability on Kubernetes

The central Redis runs on Kubernetes, on the cluster [svc-k3s-member](../svc-k3s-member/) builds. It keeps `REDIS_PASSWORD`, the user `default` and the key prefixes of Compose. The embedded Redis stays a container of its app.

**Pods.** Three instances run on three servers, each with a volume of `services.redis.cluster.storage` on its own server. Each pod holds three programs of the official image: Redis, a Sentinel, and the keeper. Sentinel notices a lost writer and picks a new one, as on Swarm. The keeper decides after every start whether its instance may take writes. No pod runs as root, none has a capability, and the root file system is read-only.

**Why no operator.** Requirement 168 asked for a trial with the operator of OT-CONTAINER-KIT first. The machine of the trial could not load its images, neither from `quay.io` nor from `ghcr.io`, so the second way of the requirement was built. It needs no further image and no rights in the cluster.

**When an instance takes writes.** Redis starts as a replica of nobody and never as a writer. The keeper opens it only in one of these cases:

- Two of the three Sentinels name it as the writer, and its disk held the whole data before.
- All other instances answer and say that they hold no data. Then the one with data opens, or the first instance when none has data.

An instance without data takes no write while another one is missing, because the missing one may hold the data. It asks for the data as soon as there is a writer.

**A writer that hung.** When the server of the writer hangs and wakes up later, the Sentinels may name another one by then. The keeper asks them in every look, and closes its instance at once when two of them name another one. Until that look, about a second, the old writer still confirms commands. That concerns only clients whose proxy hung on the same server, and these writes are lost like the last ones before the fault. A Sentinel that waits for a new writer that died as well is started again by the keeper, so it picks once more.

**Which instance the Sentinels may pick.** An instance that copied from the writer until a moment ago can be picked. Every other one first says how many seconds ago it last heard from a writer while it held the same data: one that has just started, one that has been cut off for `services.redis.cluster.keeper.silence_seconds`, and a former writer that has not copied from the new one yet. Only the instance with the newest data can be picked then, and only while no other one is silent, except the lost writer itself. So a server that comes back after an hour never replaces the newer data of one that kept running. An instance without data is never picked. The files `complete` and `heard` on the volume keep this across a restart.

**How an app gets in.**

- The app connects to `redis-central.svc-db-redis.svc`, with the port and the password it has under Compose. The `engine` lookup answers with this address.
- This address leads to a small HAProxy on the server of the app, or on another server while that one has none. A connection opened in that moment stays on the other server. If that server dies too, the app notices only when its own time limit for an answer ends. The proxy asks every instance whether it is the writer and whether a replica copies from it. When the writer moves, the proxy closes the old connections, and the app connects again.
- Only the apps that use this Redis reach the proxy, on the port of Redis only. No app reaches an instance.
- A new `REDIS_PASSWORD` works after one deploy. The instances restart one after the other, so the old password is refused then and its connections are closed. There is no carry as in the standalone form: between this deploy and the deploy of an app, the app is refused. Deploy both in one run.
- A new `REDIS_SENTINEL_PASSWORD` or `REDIS_REPLICA_PASSWORD` ends all instances together, because they could not talk to each other during a change one by one. A new `REDIS_HAPROXY_CHECK_PASSWORD` reaches the instances first and the proxies after them. In all three cases the writes wait until the deploy is done.

**What can be lost.** A replica copies a write a moment after the writer confirmed it. When the server of the writer is lost, the last confirmed writes can be lost with it, in one span of `services.redis.cluster.loss_seconds` at most. A writer without a replica that answered in the last `max_lag_seconds` refuses writes. Redis checks this once a second and the proxy as often. The value is 3 seconds and not the 10 of the Swarm form, because a writer that is cut off would otherwise confirm writes for longer than the new writer needs to open. Redis has no backup, as on Compose and Swarm.

**What it needs.** The deploy checks the cluster before its first change and names what is missing: three servers that take pods, the storage class of `services.redis.cluster.storage_class`, a network that enforces its rules, and a cluster that holds no data of another release line. The cluster of a customer is refused: `modes.kubernetes.own_cluster` in `meta/services.yml` says so.

**A new release line.** An instance reads the files of an older Redis but not those of a newer one, and a replica may not copy from a newer writer. So the deploy refuses a new release line while Redis holds data. Its data are a cache and queues that nobody backs up. Stop the apps, delete the cluster and its volumes, and deploy again:

```bash
kubectl --namespace svc-db-redis delete statefulset redis
kubectl --namespace svc-db-redis delete persistentvolumeclaim data-redis-0 data-redis-1 data-redis-2
```

**A deploy while a server is lost.** Two servers that answer are enough once the instances exist. New settings, a new image and new passwords of Redis wait: Kubernetes renews an instance only while all others run. The deploy names what waits and goes on with the rest. Run it once more when all three are back. The passwords the instances use among themselves always wait for the third server, because all instances have to end together for them.

**A server that never comes back.** [Remove the server](../svc-k3s-member/README.md#operations) with `make k3s-forget-server host=<name>`. The command gives up its instance together with its volume, but only while an instance on another server is ready. The instance then starts empty on another server and copies the data. If the server is in the wrong hands, change all four passwords of the role with the next deploy.

**No instance takes writes.** After a loss of several servers, all instances that are left can wait for one that is missing, because it may hold newer data. The log of the keeper says what it waits for:

```bash
kubectl --namespace svc-db-redis logs redis-0 --container keeper
kubectl --namespace svc-db-redis exec redis-0 --container keeper -- sh -c '. /scripts/common.sh; look "$OWN_ADDRESS"; named_by $INSTANCES'
```

The second command prints the state of the instance, and then how many Sentinels answered and which address they name. Bring the missing server back. If that is impossible, give its instance up as described under "A server that never comes back". As soon as all three answer, the instance with data opens; without any data, Redis starts empty.

**All data lost.** When all three volumes are gone, Redis comes back empty by itself as soon as three instances run. If the namespace is gone as well, one deploy brings it back.

**Planned move of the writer.** A pod that ends gives the writer away first: it takes no write for a moment, waits until a replica has everything, and lets the Sentinels pick it. So `kubectl drain`, a new image and new settings lose nothing. While one instance is missing, Kubernetes refuses to empty a second server.

**How long the writes wait.** The time runs from the fault to the first confirmed write of a new connection. For a planned change it is the longest time a client got no answer. Measured on three k3s 1.37.4 servers without a worker, which shared one machine with four processors, with two copies of the name service. Real servers may differ.

| What happens | Target | Rounds | Measured |
|---|---|---|---|
| The server of the writer is dead | 90 s | 14 | 48 to 80 s |
| The server of the writer hangs | 90 s | 2 | 43 to 68 s |
| The server of the writer is cut off | 90 s | 3 | 51 to 69 s |
| Two servers are lost, and one comes back | 300 s | 1 | 127 s |
| The pod of the writer is gone | 30 s | 2 | 9 to 11 s |
| The proxy of the app is gone | 10 s | 1 | 0.6 s |
| Planned change, per move of the writer | 10 s | 3 | 3.8 to 4.4 s |

No confirmed write was missing in any of these 26 rounds.

**Why some rounds take 45 seconds and more.** The new writer is there after about 8 seconds. But until Kubernetes notices the lost server after 40 seconds, some new connections still go to the proxy and the name service on it, and get no answer. A server that ran a copy of the name service or led the control plane costs more than one that did not. With a single copy of the name service one round took 105 seconds, so [svc-k3s-member](../svc-k3s-member/) runs two. A busy control plane costs time as well: in an earlier series one of eleven rounds took 97 seconds, more than the target, because other work on that machine made the two control planes that were left start again at the same moment.

**The fault test.** `python -m utils.roles.db.faults --engine redis` causes one fault several times, as described in the [guide of the central PostgreSQL](../svc-db-postgres/README.md#high-availability-on-kubernetes). Its clients write rising numbers and read them back. A round fails when a confirmed write is missing that was confirmed more than `loss_seconds` before the end of the old writer, or by the next one. When the writer lives on, none may be missing.

## Features

- **Central or embedded** selected per consumer via `services.redis.shared`.
- **Sentinel HA (alpha)** three instances and three Sentinels behind an HAProxy write endpoint on Swarm.
- **High availability on Kubernetes** three instances and three Sentinels on three servers, and a proxy on every server.
- **Key prefixes** one prefix per consumer, `{entity}:`, on the shared `default` user.
- **Rotation without a crash loop** the replaced password stays accepted until every server role has redeployed.
- **Node-local state** on-disk state stays node-local (never on NFS) in swarm.
- **Built-in healthcheck** authenticated `redis-cli ping`.

## Further Resources

- [Official Redis Docker image on Docker Hub](https://hub.docker.com/_/redis)
- [Redis ACL documentation](https://redis.io/docs/latest/operate/oss_and_stack/management/security/acl/)
- [Docker Compose reference](https://docs.docker.com/compose/compose-file/)
