# PostgreSQL

## Description

This Ansible role deploys and configures a PostgreSQL database in a Docker container using Docker Compose. It is designed to simplify database administration by automating the creation of networks, containers, and essential database tasks (such as database and user creation) for a secure and high-performance environment.

## Overview

Built for environments that demand reliability and ease of management, this role:

- Sets up a dedicated Docker network for PostgreSQL.
- Deploys a PostgreSQL container with secure configurations and automated healthchecks.
- Automates tasks like database creation, user setup, and privilege assignments to streamline your workflows.

## Purpose

The purpose of this role is to provide an effortless way to deploy a PostgreSQL database via Docker. It minimizes manual interventions while ensuring that your database is configured securely and reliably for both production and development scenarios.

## Features

- **Automated Deployment:** Installs PostgreSQL with minimal manual steps.
- **Robust Administration:** Automatically creates databases, users, and assigns privileges.
- **Enhanced Security:** The service is bound to `127.0.0.1:5432`, restricting access and enhancing security.
- **Seamless Docker Integration:** Works harmoniously with Docker Compose and other roles in your infrastructure.
- **Automatic Major Upgrades:** Detects an older cluster in the data volume and upgrades it major by major with `pg_upgrade --link`, see [Upgrade.md](Upgrade.md).
- **Sign-in Log:** The server writes every accepted and every refused sign-in to its container log, which reaches the journal under the tag `svc-db-postgres`. The line names the address of the client and the account it tried; with high availability every application arrives through HAProxy, so the address is that of HAProxy. Errors and warnings stay in the log, without the `STATEMENT` line of the server.

## High Availability on Swarm (alpha)

Listing one host in the `svc-db-postgres` inventory group renders the standalone form shown above, unchanged. Listing three or more Swarm nodes renders the HA form: one Patroni-managed instance `postgres-<host-id>` per host, pinned to it with its own volume, coordinated through the shared etcd of `svc-dcs-etcd`, behind an HAProxy write endpoint that keeps the service name `postgres`. Applications need no change. Two hosts are accepted with a warning and give no drain safety.

| Engine | Tier | One node lost | Two nodes lost | Isolated old primary |
|---|---|---|---|---|
| Postgres | durable | 0 acknowledged writes lost | writes stop, nothing lost | cannot commit: no synchronous standby acknowledges |

**Durability promise.** No acknowledged write is lost when one node is lost. Once no synchronous standby is left, writes stop and nothing is lost (`synchronous_mode: quorum`, `synchronous_node_count: 1`, `synchronous_mode_strict: true`). When etcd loses quorum, the primary keeps serving only through `failsafe_mode` while it still reaches every member; otherwise it demotes. The recovery point after losing the whole cluster is the last successful SQL dump.

**Failover budget** (derived from `ttl 20`, `loop_wait 5`, `retry_timeout 7`, `primary_start_timeout 10` and the HAProxy check timings):

| Instance kill | Node crash, hang or partition | Rolling change |
|---|---|---|
| ≈ 28 s | ≈ 30 s | ≈ 4–6 s |

**Measured write gap** on the 3+1 swarm lab, locally (`make act-swarm-data engine=postgres`) and on the hosted CI runner (`cron-test-swarm-data.yml`), with no acknowledged write lost in any scenario:

| Scenario | Write gap |
|---|---|
| Instance kill | 16.1–17.9 s |
| Node crash | 25.0–25.9 s |
| Node hang | 19.9–25.9 s |
| Node partition | 18.3–25.6 s |
| Leader loss (etcd) | 25.1–25.7 s |
| Rolling change | 3.5–4.4 s |
| etcd rebuilt from backup | 0.4–0.5 s |
| Forget a node and re-clone it | 9.4–9.5 s; full strength after 1691–2281 s |
| Standalone form | 0.3–0.6 s |
| Standalone to HA migration | 0.3–0.4 s |

**How it is wired.**

- The image is rendered per form: only when `POSTGRES_HA` is true does `templates/Dockerfile.j2` install the PGDG `patroni` package (exact apt pin, also looked up in the PGDG archive, because the main repository drops older builds) and `python3-etcd` and start through `patroni-entrypoint.sh`; the standalone image runs plain `postgres`.
- One `patroni.yml` is shared by every instance as a Swarm secret; the member name comes from the per-instance `PATRONI_NAME` variable, and `patroni-entrypoint.sh` advertises the instance's own address on the engine-internal overlay as its connect address, so replication and rewind connections arrive from the subnet `pg_hba` admits.
- The `-c` tuning flags of the standalone form move into Patroni's cluster configuration, which every deploy re-applies with `patronictl edit-config`. Settings that need a restart are rolled out in order: replicas one at a time, each healthy and streaming before the next, then `patronictl switchover` to a synchronous replica, then the old primary.
- A change to an instance's image, command, environment, resources, placement, secrets, configs or bind mounts rolls the instances one at a time even though every instance is its own Swarm service: before the stack deploy, `sys-svc-compose` compares each instance's rendered spec with the running one, moves the changed replicas to their rendered spec one by one (each converged and healthy before the next), runs `patronictl switchover` away from the primary, then moves the old primary. Changes to other parts of the spec (networks, healthcheck) still reach every instance in one stack deploy.
- `pg_hba` admits replication (`replicator`) and `pg_rewind` (`rewinder`) only from the engine-internal overlay subnet (`meta/networks.yml` `internal.subnet`), and application logins with `scram-sha-256`, on the local socket too, where backup and restore connect. Only the superuser signs in there by its system user, for Ansible.
- Patroni REST listens on port 8008; state-changing calls require the `POSTGRES_PATRONI_RESTAPI_PASSWORD` credential. HAProxy marks the primary by `GET /primary` with a 3 s check timeout and drops it after 5 failed checks (`ha.endpoint.check_timeout` and `check_fall`, against the 1 s and 3 of the other engines): a new leader only appears after Patroni's `ttl`, so a slow answer from a CPU-starved host must not cut the sessions of a primary that still holds the lock. A demoted primary answers 503 at once, which still takes it out within about 2.5 s.
- Database provisioning runs as idempotent SQL fed on stdin to `psql -v ON_ERROR_STOP=1`, executed as `postgres` over the peer socket inside the current primary. No password appears in argv.

**Networks.** The HA form uses three encrypted overlays. The application-facing `postgres` overlay is joined only by HAProxy, so applications reach only the write endpoint. The stack-scoped `internal` overlay (subnet in `meta/networks.yml` `internal.subnet`) carries the instances, HAProxy and Patroni REST. The instances also join the etcd overlay; nothing else does. No port is published.

**HAProxy.** Official `haproxy` image, running as its non-root `haproxy` user with a read-only root filesystem and a tmpfs `/tmp`; no stats page, the admin socket is a local unix socket in `/tmp`, no Docker socket and no extra capabilities.

**Sizing.** The HA claim needs at least 4 vCPU, 16 GiB RAM and SSD or NVMe per manager. Memory reservations per node:

| Item | Reservation |
|---|---|
| Postgres instance | 3 GiB |
| MariaDB instance | 2 GiB |
| OpenLDAP instance | 1 GiB |
| Redis instance | 128 MiB |
| etcd member | 256 MiB |
| HAProxy, one replica per engine (4 × 64 MiB) | 256 MiB |
| Sentinel | 32 MiB |
| OS and dockerd | ≈ 1 GiB |
| **Total before any application** | **≈ 7.7 GiB, plan 8 GiB** |

The writer elector counts inside the MariaDB and OpenLDAP limits. Limits add up to about 13 GiB, which is why 16 GiB is the minimum. Applications on the same managers need room on top; larger installs move applications to workers.

### Runbooks

- **Migrate a standalone install:** add hosts to the `svc-db-postgres` group and re-run. The instance hosts must also be in the `svc-bkp-volume-2-local` group: the deploy backs the engine up before it changes anything, aborts when the backup fails, and refuses to start the migration when no backup host is configured. The deploy then creates the replication and rewind roles while still standalone, stops the old service, and Patroni adopts the existing data directory on the legacy volume as the first primary; the new instances clone with `pg_basebackup`. This is a short planned write outage, not zero-downtime. Going back to standalone goes through backup and restore.
- **Planned switchover:** `patronictl -c /var/run/postgresql/patroni.yml switchover postgres --candidate <member> --force` inside any instance.
- **Replace a lost node:** forget the node, list the replacement host in the group and re-run; the new instance clones itself. Between loss and replacement the cluster runs 2 of 3 and the promise covers the first loss only.
- **Replacing hosts:** change one host per deploy, and deploy again only when every running instance is healthy. The deploy stops before its first change to Postgres when more than one running instance would leave, or when no majority of the running instances would stay with a healthy copy; of two instances, one has to stay. When hosts are gone for good, remove their services with `docker service rm` on the first manager and re-run.
- **The health gate fails during a migration:** while none of the added instances was ever healthy, they hold no write that the original host lacks. Remove their services with `docker service rm` on the first manager, take all added hosts off the group and re-run. When Patroni never started on `postgres_data`, the standalone form comes back on it. Otherwise the deploy stops; go on with **Back to standalone** and the backup the deploy made before the migration. Before you list the added hosts again, remove `postgres_data_<host-id>` on them. No test covers this way back yet.
- **Back to standalone:** not supported in place; go through backup and restore. Patroni replaces the configuration in the volume, and plain `postgres` would start read-only with it or never finish a write, so the deploy refuses to start the standalone form on such a volume. Stop the write endpoint with `docker service scale --detach=false postgres_postgres=0` on the first manager, so that nobody writes after the dump. Make the dump inside the primary, remove the services of all instances with `docker service rm` on the first manager, copy the volume `postgres_data` there to a safe place and remove it, list only the first manager, re-run and restore the dump.
- **etcd disaster:** bootstrap an empty etcd and re-run while every instance runs. Before it changes any instance, the deploy restarts the one with the newest data, waits until it leads, restarts the others and re-applies the cluster configuration. When two instances do not answer it stops before any restart; bring their hosts back and re-run. When the instance with the newest data cannot log in to the new store, because the password or the certificates of etcd changed too, the deploy restarts nobody before and moves this instance to its new form first.

## High availability on Kubernetes

On the cluster of [svc-k3s-member](../svc-k3s-member/) the role runs three PostgreSQL instances on three servers. One instance is the writer, the two others are its replicas. The operator of [svc-db-cloudnativepg](../svc-db-cloudnativepg/) starts them and picks a new writer when a server dies. The role installs the operator by itself. [svc-bkp-kubernetes-2-local](../svc-bkp-kubernetes-2-local/) saves each database with its app and brings it back alone. It never copies the volumes of the instances.

**What it promises.** A write is confirmed once one of the two replicas has it. No confirmed write is lost when one server is lost. With two servers gone the writes wait, and nothing is lost. An app gives this protection up when it switches `synchronous_commit` off.

**How an app gets in.**

- The app connects to `postgres.svc-db-postgres.svc`, with the port, the user, the password and the database it has under Compose. The `database` lookup answers with this address.
- This address leads to a small HAProxy on the server of the app, or on another server while that one has none. The proxy asks every instance whether it is the writer. When the writer moves, the proxy closes the old connections, and the app connects again. A quiet connection stays open for 24 days.
- A proxy that ends answers for `services.postgres.cluster.drain_seconds` more, until no server leads a new connection to it. Kubernetes binds a connection to one proxy with its first packet, and every repeat of that packet goes to the same proxy. Without this wait, an app that connected in the moment its proxy ended heard nothing for 71 to 135 seconds.
- Only the apps that use this database reach the proxy, on the port of PostgreSQL only. No app reaches an instance.
- The role applies one `DatabaseRole` and one `Database` per app. When somebody deletes them, the login, the database and its data stay, and the next deploy brings the objects back.
- A new password in the inventory works after one deploy. The old one is refused then, and the connections opened with it are closed. If a deploy stops between these two steps, the next one closes the connections that were opened before it stored the new password.
- SQL that a role runs as administrator goes to the local socket in the pod of the writer. No administrator password exists.

**A server that hangs.** Its programs stand still, but its kernel still accepts connections. PostgreSQL sets no limit for an answer that never comes, so the replica that is left would wait for the old writer, and the new writer could confirm nothing. A small second container in the pod of each instance, the receiver guard, ends such a connection. Its two limits are in `services.postgres.cluster.receiver_guard`. The operator has no field for this container, so the role adds it through the annotation `cnpg.io/podPatch`. A changed guard restarts the instances one after the other, and the writer moves once.

**A new image.** The operator refuses a new image together with new settings of the engine. When both change, the role first brings the settings to the running image and then changes the image. A cluster that is not healthy gets the new image at once, so a wrong image can be corrected. While a server is lost, both wait; see "A deploy while a server is lost".

**How often an instance tries again.** `services.postgres.cluster.retry` holds two waits: how often the next writer asks for the lease of the writer, and how often a replica tries to reach the new writer. Both are shorter than the defaults of the operator and of PostgreSQL. With the defaults, a planned move could take longer than its target.

**What it needs.** The deploy checks the cluster before its first change and names what is missing: three servers that take pods, the storage class of `services.postgres.cluster.storage_class`, a Kubernetes version that the operator supports, a network that enforces its rules, and a cluster that holds no data of another release line or under another name than `services.postgres.cluster.name`. The rules of the network are tried once, before the first instance exists, with small test pods in a namespace that is deleted afterwards. A cluster that runs already is not stopped by a newer Kubernetes: the deploy names the version and goes on. The cluster of a customer is refused: `modes.kubernetes.own_cluster` in `meta/services.yml` says so, and the check of the inventory names the role before a deploy starts.

**A deploy while a server is lost.** The three servers are counted before the first instance exists. Later two servers that answer are enough, so an app that uses PostgreSQL can be deployed while one server is lost; [svc-k3s-member](../svc-k3s-member/README.md#operations) shows the command. The deploy waits until the writer and one replica run, and warns with the name of the lost server. It reads at its start which servers answer, and Kubernetes calls a dead server ready for 40 seconds more; when a server dies during the deploy and the deploy ends with an error, start it again. A new image and new settings of PostgreSQL itself wait: the operator changes no instance until all three run again. The deploy leaves the instances as they are, says so, and goes on with the rest. Run it once more when all three are back. An instance has its data on its own server. If that server never comes back, [remove it](../svc-k3s-member/README.md#operations) with `make k3s-forget-server host=<name>`, because Kubernetes keeps the pod and the volume of a dead server until then. The operator then copies the data to another server. On the test servers this took about a minute with little data. It needs a server without an instance. Until there is one, PostgreSQL runs with two instances, and a deploy goes on with a warning.

**A restart by hand.** `kubectl cnpg restart` restarts the instances one after the other, and the next deploy leaves it at that. A deploy with new settings, such as another `mem_limit`, asks for a restart of its own and goes on once every instance has made it. The writer moves once. PostgreSQL shares a quarter of `mem_limit` among its processes, and `mem_reservation` has to be at least as large; the deploy says so before its first change.

**A larger volume.** A volume grows only when its storage class can grow, and `local-path` cannot. The deploy names a volume that cannot become what `services.postgres.cluster.storage` and `storage_class` ask for, and changes nothing. Set the old value again to go on.

**Planned move of the writer.** Emptying a server with `kubectl drain` moves the writer away first. While one instance is missing, Kubernetes refuses to empty a second server.

**How long the writes wait.** The time runs from the fault to the first confirmed write of a new connection. For a planned change it is the longest gap between two confirmed writes, or the longest time a client that held a connection got no answer. Every time below was measured in this form: three k3s 1.37.4 servers without a worker, one instance and one proxy on each, two copies of the name service, and the proxy, the receiver guard and the waits of `services.postgres.cluster`. The instances were smaller than those of the role: one processor, 1 GB of memory, a volume of 2 GB and 100 connections. Ten pairs of clients held a connection. The three servers shared one machine with four processors, so real servers may differ.

| What happens | Target | Rounds | Measured |
|---|---|---|---|
| The server of the writer is dead | 150 s | 3 | 103 to 104 s |
| The server of the writer hangs | 150 s | 3 | 66 to 103 s |
| The server of the writer is cut off | 150 s | 3 | 66 to 72 s |
| The server of the writer is dead or cut off, and it also led the control plane and ran a copy of the name service | 150 s | 2 | 91 and 94 s |
| The server of the writer is lost, and one replica has fallen behind | 150 s | 2 | 89 and 97 s |
| The server of a replica is lost, and it ran a copy of the name service | 150 s | 3 | 52 to 71 s |
| Two servers are lost, and one comes back | 300 s | 1 | 103 s after its return |
| The pod of the writer is gone | 30 s | 3 | 9 s |
| The proxy of the app is gone | 10 s | 3 | 0.5 to 0.6 s |
| Planned change, per move of the writer | 10 s | 5 | 4 to 8 s |
| Update of the proxy alone | 10 s | 2 | 0.3 s |
| Update of the proxy together with new settings, which move the writer | 10 s | 1 | 4 s |

No confirmed write was missing in any of these runs.

**A lost replica stops writes, too.** Until Kubernetes notices that a server is lost, some new connections still go to the proxy and the name service on it, and get no answer. The writer itself can stop as well: when it does not reach the API for ten seconds, for example because its connection went to the lost server, it cannot renew its lease, stops, and starts again on the same server. This keeps two writers apart. It happened in the round that took 71 seconds.

**The name service counts, too.** A replica looks for the new writer by name. When the lost server runs the only copy of the name service, no write is confirmed until Kubernetes has started it on another server. With one copy, the case in which the lost server also leads the control plane takes 136 to 145 seconds. So [svc-k3s-member](../svc-k3s-member/) runs two copies on two servers.

**Why there is a proxy.** Without it, an app that keeps its connection open got no answer for five minutes after its writer was gone with the server. With it, the connection was closed 7 to 14 seconds after the server was lost, and the app works again as soon as the new writer confirms writes.

**A client that hears nothing.** A client that connects in the moment its proxy ends could wait in silence. The wait above and the way to another server prevent this. One of 30 test clients waited for the rest of a run for a cause that is not proven. In the 17 rounds of the table with a lost server, none of the 340 clients that held a connection was silent. An app should still have a time limit of its own for an answer.

**Extensions.** The image brings `bloom`, `pg_trgm`, `pgcrypto`, `postgis`, `unaccent` and `vector`. An app gets those it declares under `services.postgres.extensions`.

**The command test.** After a deploy, `tests/e2e/cli/test.sh` signs in as an app does. It makes a consumer of its own, with a login, a database and a namespace, connects through the Service of the apps, writes a row and asks whether the server that answered is the writer. Then it deletes everything it made. It uses no login, no password and no database of an app. On Compose and Swarm the test asks the container as before.

**The fault test.** `python -m utils.roles.db.faults` causes one fault several times and appends one line of JSON per round to the file of `--results`. A client writes a rising number every 200 milliseconds, each over a new connection, and reads everything back at the end. Two more clients keep one connection open. The program ends with an error when a confirmed write is missing, when writes are not confirmed again before the lost server is back, when one of these two clients still waits on a connection that is gone, whether it heard of that or not, or when a client waited longer than the target of the fault in `services.postgres.cluster.targets`. While one of the two clients waits, the program writes down every 30 seconds what the instances, the proxies and the servers know about its connection, and at the end of the round the logs of all pods with the time of each line. A round that breaks off ends the program with an error and writes no line; its pods and logs stay. It is for a cluster of test servers, because it kills them.

| Argument | Meaning |
|---|---|
| `--engine` | `mariadb`, `openldap`, `postgres` or `redis`, `postgres` without this argument. The targets then stand in `cluster.targets` of that engine. |
| `--fault` | `pod`, `dead`, `hangs`, `cut`, `two`, `move`, `change`, `proxy`, `all` (every pod at once), `volume` (an instance loses its volume), `copies` (every replica loses its volume while the writer runs) or `loss`. The argument may stand several times; its faults run one after the other. With `proxy` the proxy of the clients is gone at once, and instead of holding a connection they open one after the other. `loss` deletes a confirmed write on purpose, and the client has to report it. |
| `--rounds` | How many rounds to run, three without this argument. |
| `--watch-seconds` | How long a round waits for its clients at most, 300 seconds without this argument. |
| `--kubectl` | The program to use in place of `kubectl`. |
| `--hits replica` | The fault hits the server or the volume of a replica instead of the writer. |
| `--behind` | One replica falls behind before the fault. |
| `--pairs` | How many pairs of clients keep a connection open, one without this argument. A fault that hits one client in many shows itself sooner with more of them. |
| `--direct` | Two more clients go to the writer without the proxy. |
| `--access NAME=FILE` | The access file of a server that runs the API, once per server. |
| `--records` | The folder that gets one folder per round with these notes and logs. Only the user who runs the test can open them. They hold no password, and of the statements only those sent with `psql`, as the clients of the test do. |
| `--fault-command` | A program that gets one of the words `cut`, `join`, `kill`, `start`, `freeze` and `thaw`, and the name of the server. With `run` it gets the server and a command to run there, which reads its script from the standard input. |
| `--change-command` | The program that makes the planned change of the fault `change`. |
| `--application` | The app whose login, database and namespace the clients use. |
