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

## Contributing

Contributions to this project are welcome. Please submit issues and pull requests with your suggestions.

## Further Resources

- [Reset Password for MariaDB/MySQL in Docker](https://wolfgang.gassler.org/reset-password-mariadb-mysql-docker/)
