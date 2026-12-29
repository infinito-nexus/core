# PostgreSQL Major Upgrade ⬆️

Every deploy, in compose and in swarm mode, brings the cluster in `postgres_data` to the pinned major on its own, unless it runs in the HA form, see [below](#high-availability-).

## Detection 🔍

Before the container starts, the role reads `PG_VERSION` in the volume root, in `data/`, in `pgdata/` and in every `<major>/docker`.
A directory counts as a cluster only when it also holds `global/pg_control`.
When several older clusters exist, the one whose `global/pg_control` changed last is the active one; the others stay untouched.

| Found | Action |
|---|---|
| Nothing | PostgreSQL initialises `<pinned>/docker` |
| A cluster in `<pinned>/docker` | Starts on it |
| An older cluster | Upgrades it, see below |
| An older cluster with an extension no deployed role brings | Stops while the old server still runs and names the database |
| A `base` or `global` directory without the rest of a cluster | Stops, a move to another disk broke off; bring the other half back or restore the backup |
| A newer cluster | Stops, a downgrade is impossible |
| A cluster whose `global/pg_control` became `pg_control.old` and no newer cluster | Stops, an upgrade broke after `pg_upgrade --link` started; restore the backup |

## High Availability 🔱

With more than one host in the `svc-db-postgres` group nothing is upgraded.
The deploy reads the volume of every member first and stops, before it touches PostgreSQL, when one of them holds an older major: `pg_upgrade` needs a single stopped server, and in this form the other members keep writing.

- **The engine still runs standalone:** take the added hosts out of the group, deploy, and add them again once the upgrade is done.
- **The engine is an HA cluster:** keep its current major pinned, or go back to standalone through backup and restore.

## Upgrade 🛠️

1. The role probes whether the filesystem of the volume clones files.
   Without reflinks the deploy stops until `applications.svc-db-postgres.services.postgres.upgrade.backup_confirmed: true` is set after a backup.
2. It builds `postgres-upgrade:<majors>` from the pinned image plus the server packages of every older major on the path and the extension packages every deployed consumer declares, for all of these majors.
3. It stops the old server.
   Compose mode stops and removes the `postgres` container.
   Swarm mode scales the `postgres_postgres` service to zero and waits until its container is gone from the stack host; the stack deploy that follows scales it back up on the pinned major.
   The service runs pinned to the manager, so its volume is node-local on the stack host, where the role reads and upgrades it.
   A task of the service on any other node stops the deploy before the service is touched.
4. With reflinks it copies the whole volume to `<volume>.pg<old>-<timestamp>` next to it, for example `/data/docker/volumes/postgres_data.pg17-20261021T183005Z`, and keeps that copy.
5. Per major step it starts the old cluster once to read its bootstrap superuser, encoding and locale, initialises `<new>/docker` with them and with the old data checksum setting, runs `pg_upgrade --check` and then `pg_upgrade --link`, and copies `pg_hba.conf`, `pg_ident.conf` and `postgresql.auto.conf`.
6. The pinned major starts on `<pinned>/docker`.
7. The role applies the `update_extensions.sql` that `pg_upgrade` wrote, runs `vacuumdb --all --analyze-in-stages`, lists every database whose collation version differs from the C library of the new image, and removes the retired clusters.
   A listed database needs `REINDEX DATABASE` and `ALTER DATABASE ... REFRESH COLLATION VERSION`.

## Rollback ↩️

Stop the container, in swarm mode scale `postgres_postgres` to zero, and replace the volume content with the reflink copy; it holds the old cluster in the layout of the release that wrote it.
The copy shares its blocks with the live cluster only until PostgreSQL rewrites them, so delete it once the upgraded cluster is verified.

## An application with its own PostgreSQL 📌

An application that runs its own PostgreSQL instead of the central one stays on the major that wrote its volume `<entity>_database`, also when a newer one is pinned.
Every deploy reads that major from the volume and starts the image of it. A new volume starts on the pinned major.

### Move to the pinned major 🚚

First check in the documentation of the application that its version supports the pinned major, because the way back loses what the application wrote since the move.
In swarm mode, deploy the application once with this release before you set the value: that deploy gives its database the time a clean stop needs, and a move refuses data of a server that was killed.
Data of PostgreSQL 17 or older stops that deploy. Give its database the time by hand on a manager, `container service update --stop-grace-period 600s <entity>_database`, and set the value then.

Set this in the inventory and deploy:

```yaml
applications:
  <app>:
    services:
      postgres:
        upgrade:
          move_major: true
```

The shipped value is `false`, in [services.yml](meta/services.yml). A deploy stops and names the setting when it is missing.

1. The deploy brings the images of both majors to the node with the data and compares the extensions of every database with those of the new image. A missing extension stops the deploy while the old server still runs.
2. It checks that the filesystem has room for three times the size of the cluster.
3. It stops the old server and copies the cluster to `<pinned>/docker.moving` in the same volume.
4. It starts the old major on that copy without a network, loads all roles and databases into a new cluster with `pg_dumpall` and `pg_dump`, starts that cluster again and compares databases, tables and row counts.
5. It writes the fingerprints of both control files to `<pinned>/moved.json`, renames the new cluster to `<pinned>/docker` and starts the application on it.

The application is down from step 3 on. The old cluster is only read and never removed. The last message of the move names its directory. It holds a full copy of the data of your users, so remove it by hand once the application works.

`pg_hba.conf`, `pg_ident.conf` and what `ALTER SYSTEM` set come along, edits of `postgresql.conf` do not.
A cluster with tablespaces or with a linked directory, such as `pg_wal` on another disk, stops the deploy before the server does.
So does a link in the volume in place of the directory of one of the two majors, because the move writes nowhere else.

### When a move breaks off ↩️

| Broke off | The next deploy |
|---|---|
| A step failed | Nothing left to do: that deploy already started the old server again and removed the copy |
| The deploy was killed before step 5 | Starts the old server and removes the copy, then repeats the move if the setting is still `true` |
| The deploy was killed after step 5 | Finishes the clean-up and starts the new major |
| The old server was started by hand after step 5, and the new major never served | Keeps the old data, removes the new cluster, then repeats the move if the setting is still `true` |
| Both majors served after step 5 | Stops and names both directories, because each holds changes the other lacks |

Every start of a server rewrites `global/pg_control`, so a deploy knows from the fingerprints which cluster served since the move.
A cluster of PostgreSQL 17 or older gets its server back too; with the setting `false` the deploy stops after that.
Another container on the same data stops the move and the way back before anything changes, because two servers destroy a cluster.
When it comes during the move, the old server stays down. Stop that container and deploy again.
On a host without the record of a Stalwart 1.x deploy, the store check of `web-app-stalwart` runs before this recovery and asks for a running database. Start the old one by hand as its message says and deploy again.

To go back to PostgreSQL 18 or newer after a move, stop the application, set `move_major: false` and `services.postgres.version` to the old major, move `<pinned>/` out of the volume and deploy. What the application wrote since the move is lost with it.
An older major has no such way back, because no deploy starts one on its data. Its cluster stays in the volume. For a dump by hand start a server on a copy of it: a start on the cluster itself counts as use, and the next deploy stops because both served.

### Several nodes 🐝

The node the service of the database runs on decides whose data counts, and a volume that lies on one node binds the service to that node.
With `storage.backend: nfs` all nodes share one directory, so the service stays free.

| Found | Action |
|---|---|
| The service runs on a node outside the group `svc-swarm-node` | Keeps the major of its image, and the node when the data lies there; a move stops and names the node |
| Two nodes with different majors, and the service runs on one of them | Uses the data of that node |
| Two nodes with different majors, and the service runs on neither | Stops and names both places |
| The service exists but runs nowhere, and the swarm has nodes outside the group | Stops and names those nodes and the data it found, unless that lies on NFS |
| The service is bound to a node that left the swarm or joined it again under another id | Stops and names the command that binds it to the node with the data, unless that lies on NFS |
| A newer major than the pinned one | Stops and names `applications.<app>.services.postgres.version` with the value that lets the next deploy run |
| A cluster of PostgreSQL 17 or older, setting `false` | Stops before any container changes, because those images keep their data in another directory |
| An older cluster and a pinned major of 17 or older, setting `true` | Stops before any container changes for the same reason; pin 18 or newer |

## References 🔗

- [pg_upgrade](https://www.postgresql.org/docs/current/pgupgrade.html)
- [PostgreSQL Docker Image](https://hub.docker.com/_/postgres)
