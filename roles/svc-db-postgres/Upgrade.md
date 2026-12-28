# PostgreSQL Major Upgrade ⬆️

Every deploy, in compose and in swarm mode, brings the cluster in `postgres_data` to the pinned major on its own.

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

An application that runs its own PostgreSQL instead of the central one is not upgraded.
Every deploy reads the major that wrote the volume `<entity>_database` and starts the image of that major, also when a newer one is pinned.
A new volume starts on the pinned major.
A volume written by PostgreSQL 17 or older stops the deploy before any container changes, because those images keep their data in another directory.

To move such an application to the pinned major, back up the volume, dump the database with `pg_dump --format=custom`, stop the stack, move the directory `<old major>/` out of the volume, start the image of the pinned major by hand on that volume with the same database name, user and password, load the dump with `pg_restore`, stop that container and deploy again.
Do not start the application before the dump is loaded, or it sets up an empty database.

## References 🔗

- [pg_upgrade](https://www.postgresql.org/docs/current/pgupgrade.html)
- [PostgreSQL Docker Image](https://hub.docker.com/_/postgres)
