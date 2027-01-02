# MariaDB

## Description

The Docker MariaDB Role offers an easy and efficient way to deploy a MariaDB server inside a Docker container. Manage your data securely and effectively, making it ideal for production or local development.

## Overview

This Ansible role facilitates the deployment of a MariaDB server using Docker. It is designed to ensure ease of installation and configuration, with the flexibility to adapt to different environments.

## Features

- **Dockerized MariaDB**: Leverages Docker for MariaDB deployment, ensuring consistency across different environments.
- **Customizable Settings**: Allows customization of the MariaDB instance through various Ansible variables.
- **Network Configuration**: Includes setup of a dedicated Docker network for MariaDB.
- **Idempotent Design**: Ensures that repeat runs of the playbook do not result in unwanted changes.
- **Security Focused**: Implements best practices for securing the MariaDB root password.

## Prerequisites

Before using this role, ensure you have the following:

- Ansible installed on the control machine.
- Docker installed on the target host(s).
- Access to the target host(s) via SSH.

## Configuration

Configure the role by setting the required variables. These can be set in the playbook or in a separate variable file:

- `central_mariadb_root_password`: The root password for the MariaDB server.
- `database_name`: The name of the initial database to create.
- `database_username`: The username for the database user.
- `database_password`: The password for the database user.

## High Availability (alpha)

Listing three hosts in the `svc-db-mariadb` inventory group under Swarm renders the HA form: one instance per host (`mariadb-<host-id>`), pinned to it, behind an HAProxy write endpoint that keeps the `mariadb` service name. One host, or Compose, keeps the standalone form unchanged, with binary logging off. The HA form is **alpha**.

| Event | Acknowledged writes | Writes |
|---|---|---|
| One node lost | none lost | resume once the next writer holds the lease |
| Both replicas lost | none lost when the disks come back | stall until a replica returns |
| The writer and the replica that confirmed its last writes fail at the same moment | about the last second may be lost | stall until two instances run |

Trade-off: no acknowledged write is lost when one node is lost, because a commit returns only after a replica has the transaction (semi-sync `AFTER_SYNC` with a maximal timeout). The price is that losing both replicas stops writes instead of silently continuing asynchronously and losing them later.

How it works:

- Every instance runs the shared writer elector as a second process under `tini`. It holds an etcd lease (15 s, renew deadline 10 s, retry 2 s) under `/infinito/mariadb/` as the `mariadb-elector` etcd user. On winning, it keeps the lease only if its instance has the most advanced GTID position among reachable peers (ties broken by host-id), waits until its relay log is applied, stops replication and sets `read_only=0`. On losing the lease, missing the renew deadline or SIGTERM it sets `read_only=1` first, then releases the lease. Followers point themselves at the writer with `CHANGE MASTER TO … MASTER_USE_GTID=slave_pos`.
- HAProxy checks each elector's `GET /writer` (port `services.mariadb.ports.internal.writer`) and routes only to the writer.
- If the elector exits, mariadbd is stopped and the task restarts with the profile's `read_only=1`.
- A stopping writer's mariadbd is killed, not shut down cleanly: a clean shutdown would commit the transactions still waiting for an acknowledgement. It restarts as a replica (`init_rpl_role = SLAVE`), so crash recovery truncates them, like Patroni's `pg_rewind`.
- Every instance seeds itself when it starts with an empty volume, the founder included. A follower does the same when its replication stays on error 1236 for 60 s: it holds transactions the writer lacks, or the writer purged the binary log it needs. It logs its GTID position and restarts.
- To seed, an instance asks a healthy peer's elector (`POST /seed` on the `/writer` port, HMAC-signed with the replication secret) to stream a `mariadb-backup` to it, replicas before the writer. The request names the address of the instance itself, because behind a virtual IP of Swarm the source address is the load balancer. It deletes its own files only after a peer accepted. It sets `gtid_slave_pos` from the backup, replicates from that peer and marks itself ready; its elector then points it at the writer.
- The writer itself streams the backup only while no commit waits for a replica: such a commit holds a lock the backup needs. With no replica left and a write that waits, both wait until somebody helps. Ending the waiting session is no help: the server then confirms the other commits of its group, and no replica has them.
- Only the founder may create a new database: the instance the deploy names, as described in the [design](../../docs/contributing/design/database-ha-swarm.md#instance-model). It does so when no peer can donate and every other instance said after the founder's question that it is empty. Such a word is a key below `/infinito/mariadb/empty/` in etcd that expires after 120 s. An instance with data deletes its own key and tries again until etcd accepts that.
- A seed or a creation that broke off leaves `.infinito-ha-partial` in the data directory. The next start treats these files as worthless and asks for a seed again.
- A data directory without `mysql/` that holds files the role does not know stops the start. The log names the files.
- While the image creates a database, and before the first start of a seeded or upgraded copy, a temporary server answers on the socket. The entry point therefore waits for an answer over TCP, where a refused login counts too, and the deploy creates users only when the instance reports `data`.
- A deploy fills empty instances before it restarts any. The roll waits until each member is healthy, and one that waits for its copy is not. An instance whose container still starts is waited for, because nobody would fill it otherwise.
- During that step an error on one instance host stops no host, because the changes of the deploy may be what the cluster lacks. A connection that breaks stops every host: it drops the host that deploys the stack, and the others must not go on without it.
- With the mark `.infinito-ha-bootstrap` one instance is enough for a promotion. Before the deploy sets it on several full instances, it looks for a writer, because the running instances still count without a host the deploy adds. It also waits until every full instance answers: one that recovers from a crash may hold the newest write.
- Server profile: semi-sync `AFTER_SYNC`, `rpl_semi_sync_master_timeout` at its maximum, the semi-sync master side switched on by the elector only on the writer (a replica that logs applied events with `log_slave_updates` would otherwise wait forever for acknowledgements no replica of its own sends), `sync_binlog=1`, `sync_relay_log=1`, `gtid_strict_mode=1`, `log_slave_updates=1`, a file-based binary log and `read_only=1` by default. `log_bin_trust_function_creators=1` lets consumers without `SUPER` create triggers and stored functions, as they can on the standalone form, which logs no binary log; with `binlog_format=ROW` their bodies are not replayed on the replicas. `server_id` is a hash of the host-id; a collision inside the group fails the deploy.
- The replication user, the elector's SQL user and the elector's etcd password reach the containers as Docker secrets. Application passwords stay in env files.
- Provisioning runs the same idempotent SQL as the standalone form (database, user, grant, `MARIADB_ENCODING` / `MARIADB_COLLATION`) by exec into the writer over its local socket, with credentials from a mounted option file, never on the command line.
- The image and version are the same in both forms, on the role's rolling 13.x pin. There is no downgrade.

Networks: the application-facing `mariadb` overlay is joined only by HAProxy. The instances, HAProxy and the elector's `/writer` live on the stack-scoped, encrypted `internal` overlay (`meta/networks.yml` `internal.subnet`); the instances also join the etcd overlay. No port is published. HAProxy runs the official image as its non-root user with a read-only root filesystem, no stats page and a local admin socket.

Exceptions to the hardening baseline: the HA entrypoint of the MariaDB container runs as root, as the stock entrypoint does, because it locks and re-owns the data directory and must stop mariadbd when the elector exits. It starts the elector, the seed receiver and `mariadb-backup` as `mysql` through `gosu`, and the secrets the elector reads (mode `0400`) are owned by uid and gid 999 (`mysql`) in `meta/volumes.yml`. The MariaDB root filesystem stays writable, as in the standalone form.

The replication and elector SQL users exist only for the internal overlay's subnet. Peers address each other by `peer-mariadb-<host>`, an alias on the internal overlay alone, so no peer connection leaves from the etcd overlay; accounts for any other host are dropped on deploy. The elector's HTTP port and the seed port still listen on every interface, so they stay reachable from the etcd overlay at the TCP level; the seed handshake is HMAC-bound to both addresses. The elector's network user holds only `SLAVE MONITOR`, which ranking peers by GTID position needs; every write the elector makes goes through the local `mysql` user over the socket.

Sizing: one instance reserves 2 GiB (limit 4 GiB), the elector included. The per-node arithmetic for all engines is in the `svc-db-postgres` README: ≈ 8 GiB reserved per node before applications, 16 GiB minimum.

### Alternatives considered

replication-manager (redundant arbitration is a paid feature, no fencing), MaxScale (the free line is frozen, later lines are licensed), Orchestrator (archived upstream) and Galera (restricts applications: primary keys for `DELETE`, no `LOCK TABLES`) were rejected; the full reasoning lives with the database HA requirement.

### Runbooks

- **Migrating from standalone:** add hosts to `svc-db-mariadb` and re-run. The instance hosts must also be in the `svc-bkp-volume-2-local` group: the deploy backs the engine up before it changes anything, aborts when the backup fails, and refuses to start the migration when no backup host is configured. The original host's instance restarts once into the HA profile on the legacy volume (this turns on binary logging and GTID), bootstraps the replication users, wins the lease, and the new instances are seeded from it. Expect a short planned write outage. Going back to standalone in place is not supported; use backup and restore.
- **Adding or replacing an instance:** list the host and re-run. An instance with an empty volume seeds itself from a healthy replica (the writer if none is), as described above. Before it restarts any instance, the deploy lets the full ones elect a writer and waits for the copies. The only full instance may do that for ten minutes. Several full ones without a majority may, too, but only when there is no writer and all of them answer. If the only full instance restarts later than that while a copy still runs, nobody writes until the next deploy. The wait lasts up to `MARIADB_HA_PRIMARY_SEED_TIMEOUT` for each empty instance. When a copy does not arrive, the deploy goes on, because its changes may be what the cluster lacks, and fails at the later wait for the same copy. When the connection to an instance host breaks, it stops. Ansible only waits for it to become ready (up to `MARIADB_HA_PRIMARY_SEED_TIMEOUT`), carries a password rotation into it, waits until it has caught up with the writer and fails with its replication errors when it does not.
- **Changing the root password:** the scale-to-zero reset is refused in the HA form. Update the inventory credential and re-run: the deploy logs in with the previous password and keeps it in `root.cnf.previous` until every instance has taken the new one, so a deploy that broke off can be repeated with the same new password. By hand, run `ALTER USER` for `'root'@'localhost'` and `'root'@'%'` on the writer (it replicates), update the inventory credential and re-run.
- **Rolling upgrade or restart-requiring change:** a change to an instance's image, command, environment, resources, placement, secrets, configs or bind mounts is rolled by the deploy itself: before the stack deploy, `sys-svc-compose` compares each instance's rendered spec with the running one and moves the changed replicas to their rendered spec one at a time, each converged and healthy before the next, then the old writer last; its SIGTERM turns it read-only and releases the lease, and the most advanced replica takes over. For a restart-requiring change to another part of the spec do the same by hand: replicas first, then `docker service update --force` on the writer's service.
- **Replacing hosts:** change one host per deploy, and deploy again only when every running instance is healthy. When a new instance needs another deploy to become healthy, put the leaving host back on the list for it. The deploy stops before its first change to MariaDB when more than one running instance would leave, or when no majority of the running instances would stay with a healthy copy; of two instances, one has to stay. Two leaving hosts could acknowledge a write to each other that the others never get. The host that left still holds a full copy of every database: once the new instance is healthy, remove its volume `mariadb_data_<host-id>` there (`mariadb_data` on the host that was migrated).
- **A host is gone for good:** take it out of every inventory group, put the new host in its place and [forget the lost node](../svc-swarm-manager/README.md#forgetting-a-lost-node). When the deploy stops because several hosts are gone, remove the services of the lost hosts with `docker service rm` on the first manager and re-run. When most of the disks are gone, the deploy goes on with the copy that is left. It can lack writes that only the lost instances had acknowledged, so compare it with the last dump.
- **An instance waits and logs `no peer can donate a seed yet`:** it found no copy, or a peer has not said that it is empty. Bring the hosts it names back, or take a host that is gone for good off the list, and re-run. No instance creates a database while a listed host is silent.
- **An instance logs `this copy diverged from the writer`:** it keeps its old copy until a peer donates a new one, and it does not serve. Normally this needs no help. When every other copy is gone for good, this one is the last. Compare it with the last dump: it can hold writes that nobody acknowledged, and it lacks every write after it diverged. To go on with it, delete `.infinito-ha-reseed` from its volume and restart its service. Remove the services of the lost hosts as above, put at least one new host in their place, because one listed host means the standalone form, and re-run. The deploy makes this copy the first writer.
- **An instance logs that its data directory holds no database but is not empty:** files are missing or a foreign file lies in the volume. Put the missing files back. When a peer holds the data, move the named files out of the volume; the next start seeds the instance.
- **Every host with data is gone for good:** remove the services of all instances as above, also of those that wait with an empty volume. An instance that logs `this copy diverged from the writer` still has data: go on with its entry above instead. Otherwise remove every volume `mariadb_data` or `mariadb_data_<host-id>` that holds the file `.infinito-ha-partial`: its content is half a copy, and the mark would hide a later database there. Then re-run and [restore the last dump](../svc-bkp-volume-2-local/README.md#database-ha-on-swarm). Writes since that dump are lost.
- **The health gate fails during a migration:** while none of the added instances was ever healthy, they hold no write that the original host lacks. Remove their services with `docker service rm` on the first manager, take all added hosts off the group and re-run; the engine returns to the standalone form on `mariadb_data`. The deploy refuses that while an added instance still runs, because it can hold writes the original host lacks. Before you list the added hosts again, remove `mariadb_data_<host-id>` on them. No test covers this way back yet.
- **Both replicas down:** writes stall by design. Bring one replica back; writes resume when it acknowledges.

## High availability on Kubernetes

On the cluster of [svc-k3s-member](../svc-k3s-member/) the role runs three MariaDB instances on three servers, with a volume each. One instance is the writer, the two others are its replicas. The writer elector of the Swarm form picks the writer here too, with a Kubernetes Lease in place of the key in etcd. [svc-bkp-kubernetes-2-local](../svc-bkp-kubernetes-2-local/) saves each database with its app and brings it back alone. It never copies the volumes of the instances.

**What it promises.** A write is confirmed once one of the two replicas has it. No confirmed write is lost when one server is lost. With two servers gone the writes wait without a limit, and nothing is confirmed.

**How a writer is chosen.**

- The replica with the newest write takes the Lease `mariadb-writer`. It applies all it received, only then opens for writes, and labels its pod `infinito.nexus/engine-role=writer`. The Service `mariadb-rw` leads to the pod with this label.
- It gives the lead back in the other order: it closes for writes, drops the label, then drops the Lease.
- A writer renews its Lease every 2 seconds. When it has not reached the API for 13 seconds, it ends its engine by its own clock. The Lease passes on after 15 seconds at the earliest, so there are never two writers.
- Each time an instance takes the Lease, the Lease counts one up. The writer makes its server id from this number, so every write says which writer made it. A write of a later writer counts as newer than any write of an earlier one, whatever the numbers behind them are. That matters when a replica received a write that nobody confirmed and comes back late: it never counts as the holder of the later write with the same number. MariaDB refuses to go on from such a write, and after a minute the replica copies a healthy instance.
- An instance opens for writes once in the life of its engine. A former writer may hold writes that nobody confirmed. Its engine is killed and not stopped, so these writes are thrown away at the next start, and it follows the new writer without help.
- MariaDB does not start when a new table or a new login stands behind a write that it has to throw away. After three such starts in a row the instance asks the others for a new copy and keeps its own until one of them agrees. When none does, it tries its own copy again.
- An instance without data founds a new database only when both others have said, after its question, that they hold none. Otherwise it copies a healthy one, a replica first. This also holds when all pods start at the same moment. The first instance, the only one that may found, says that it holds none, too, while it waits: an instance with data that wants to lead asks for this word from each one it cannot compare itself with.

**How an app gets in.**

- The app connects to `mariadb.svc-db-mariadb.svc`, with the port, the user, the password and the database it has under Compose. The `database` lookup answers with this address.
- This address leads to a small HAProxy on the server of the app, or on another server while that one has none. The proxy asks every instance whether it is the writer. When the writer moves, the proxy closes the old connections, and the app connects again.
- Only the apps that use this database reach the proxy, on the port of MariaDB only. No app reaches an instance.
- The role creates one database and one login per app, with the character set and the sort order of the other forms. The login reads no database of another app.
- A new password in the inventory works after one deploy. The old one is refused then, and the connections opened with it are closed.
- SQL that a role runs as administrator goes to the local socket in the pod of the writer. `root` signs in there as the user of the pod only, so no administrator password exists on Kubernetes. An instance that is not the writer refuses such a call before its first statement, so the deploy or the restore fails and changes nothing.

**The pods.** They run as uid and gid 999, without a capability and with a read-only root filesystem. They write to their volume, to `/run/mysqld` and to `/tmp`. Their account may use the Leases and label the pods of its own namespace, and it reads no Secret.

**What it needs.** The deploy checks the cluster before its first change and names what is missing: three servers that take pods, the storage class of `services.mariadb.cluster.storage_class`, a network that enforces its rules, and instances that hold data of the same release line, in volumes of the size and class that `services.mariadb.cluster` asks for. The rules of the network are tried once, before the first instance exists, with small test pods in a namespace that is deleted afterwards. The cluster of a customer is refused: `modes.kubernetes.own_cluster` in `meta/services.yml` says so, and the check of the inventory names the role before a deploy starts.

**A deploy.** New settings or a new image restart the instances one after the other, and the writer moves. A deploy without a change restarts nothing. New passwords of the instances among themselves reach the running pods as a file, so they restart nothing either; for up to 90 seconds afterwards the instances may not be able to rank each other, and a writer that is lost in that time is followed later. An image that was built anew has a new id and so counts as a new image, even with the same content.

**A deploy while a server is lost.** Two servers that answer are enough, so an app that uses MariaDB can be deployed meanwhile. A new image and new settings of MariaDB wait, because a restart of one of the two instances left would stop the writes. The deploy says so. Run it once more when all three are back.

**A server that never comes back.** An instance has its data on its own server, and Kubernetes keeps the pod and the volume of a dead server. [Remove the server](../svc-k3s-member/README.md#operations) with `make k3s-forget-server host=<name>`. The instance then starts on another server without an instance and copies its data from a replica. Until there is such a server, MariaDB runs with two instances.

**An instance waits and logs `no peer can donate a seed yet`.** It found no copy, or another instance has not said that it is empty. Bring the server it names back, or remove it as above. No instance founds a database meanwhile.

**Both replicas lost their volumes.** MariaDB goes on by itself. While no app writes, they copy the running writer. A write that waits for a replica holds such a copy up. So once a write has waited for ten seconds and both others are empty, the writer starts anew, stays closed, and gives a copy. It opens when the first replica has it. No confirmed write is lost. The writes nobody confirmed are kept too, because they exist in no other log. How long this takes depends on the size of the data, and no app can write or read meanwhile. The volume of the writer is the only copy until then, so never delete it. Never end a waiting session with `KILL`: that confirms writes which exist only once. The round `copies` of the fault test causes this. It has not run in a cluster yet.

**One replica lost its volume and the server of the other is gone.** Nobody can say that the lost server holds no newer write, so a write that waits already is confirmed only once that server is back or [removed](../svc-k3s-member/README.md#operations).

**A copy breaks off.** When either side of a copy between two instances hears nothing for 60 seconds, it ends. The value is `cluster.seed_silence_seconds` in [meta/services.yml](meta/services.yml). The instance starts again and asks for a new one.

**Every volume is gone.** The instances found one new database by themselves, without a login or a database of an app. [Deploy first, then restore the apps](../../docs/administration/kubernetes.md#the-cluster-is-lost-) from the last backup.

**The program that picks the writer stands still.** The cluster asks every ten seconds whether it has gone on lately. After about a minute without a sign it starts the pod again, and another instance takes over. An instance that still copies or repairs its data has not started that program yet, so a slow start ends nothing.

**The relay log.** A replica keeps what it received in its relay log and applies it from there. After a restart it reads this log event by event before it takes part again. So it asks the writer to leave out the text of changed rows (`replicate_annotate_row_events = 0`), which can be megabytes for each statement.

**A larger volume.** A volume grows only when its storage class can grow, and `local-path` cannot. The deploy names the difference and changes nothing. Set the old value again to go on.

**Planned move of the writer.** Emptying a server with `kubectl drain` moves the writer away first. While one instance is missing, Kubernetes refuses to empty a second server.

**How long the writes wait.** The time runs from the fault to the moment the last client works again: one that opens a new connection for each write, and one that held a connection. For a planned change it is the longest time one of them got no answer. Every time below was measured in this form: three k3s 1.37.4 servers without a worker, one instance and one proxy on each, two copies of the name service. The three servers shared one machine with four processors, on which tests ran at the same time, so real servers may differ. The plain image of MariaDB was used, with the programs of the role in a volume.

| What happens | Target | Rounds | Measured |
|---|---|---|---|
| The server of the writer is dead | 90 s | 1 | 22 s |
| The server of the writer hangs | 90 s | 1 | 28 s |
| The server of the writer is cut off | 90 s | 1 | 48 s |
| The pod of the writer is gone | 30 s | 2 | 7 s |
| The pod of the writer is gone, and both replicas still have 41 writes to apply | 30 s | 1 | 17 s |
| All pods are gone at once | 90 s | 1 | 12 s |
| The writer loses its volume | 90 s | 1 | 6 s |
| Two servers are dead, counted from the return of one of them | 300 s | 1 | 90 s |
| The proxy of the app is gone | 10 s | 1 | 1 s |
| Planned move of the writer | 10 s | 1 | 7 s |

No confirmed write was missing in any of these runs, and the three instances held the same rows afterwards.

**The name service counts, too.** A new writer confirmed its first write 21 to 27 seconds after a server was lost. What came on top in the round with the server that was cut off was a client: that server also ran one of the two copies of the name service, and until Kubernetes notices the loss, some questions still go there and get no answer. The server that hung ran no copy. In a round before, on a server with one, the clients worked again only after 162 seconds, more than the target. That round froze the containers and not the k3s beside them, so it says little about a real server.

**The command test.** After a deploy, `tests/e2e/cli/test.sh` signs in as an app does. It makes a consumer of its own, with a login, a database and a namespace, connects through the Service of the apps, writes a row and asks whether the server that answered is the writer. Then it deletes everything it made. It uses no login, no password and no database of an app. On Compose and Swarm the test asks the container as before.

**The fault test.** `python -m utils.roles.db.faults --engine mariadb` causes one fault several times and judges each round; its [arguments](../svc-db-postgres/README.md#high-availability-on-kubernetes) are the same for every engine. `make test-kubernetes-data engine=mariadb part=<servers|instances|restore>` brings up a lab of three servers and a worker with one app and runs all of it. It is for test servers, because it kills them.

## Contributing

Contributions to this project are welcome. Please submit issues and pull requests with your suggestions.

## Further Resources

- [Reset Password for MariaDB/MySQL in Docker](https://wolfgang.gassler.org/reset-password-mariadb-mysql-docker/)
