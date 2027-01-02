# Backup Docker Volumes

## Description

A scheduled, deduplicating backup of every Docker container's data on this host to a local backup directory.
File payloads are captured with rsync hard-link snapshots; databases register themselves into a central seed file so each backup run also dumps a consistent SQL snapshot via [baudolo](https://github.com/kevinveenbirkenbach/backup-docker-to-local).

## Overview

This role installs the `baudolo` CLI, lays out the on-host backup tree, deploys the systemd service that drives the periodic run, and wires the cleanup-of-failed-backups dependency so partial snapshots are not retained.
Database seeding for individual apps is contributed by the consumer roles via `tasks/03_seed-database-to-backup.yml`, which they include conditionally once `svc-bkp-volume-2-local` is in `group_names`.
The first seed of a play reads `databases.csv` once through `tasks/05_read-seeded-databases.yml`; a consumer whose row already holds its credentials skips `baudolo-seed`, every other consumer still calls it at its own point in the play.
`baudolo-seed` gets the password on stdin (`--password-stdin`), so it never shows in the host's process list.

The role does not run on Kubernetes: it reads the volumes of a container engine and would report success without saving the volumes of the cluster.

## Schema

How an NFS-backed volume is captured exactly once and restored only through
its mounted backing store:

```mermaid
flowchart TD
    META["roles/&lt;role&gt;/meta/volumes.yml entry<br>(nfs: false opts out)"] -->|read by| SPOT["swarm_nfs_backed()<br>utils/storage/nfs.py<br>swarm + storage.backend=nfs<br>+ role not manager-pinned<br>+ role forces no other mode"]
    SPOT -->|same answer| COMPOSE["compose_volumes filter<br>rewrites the volume to the<br>NFS export (driver opts)"]
    SPOT -->|same answer| GATE{"is svc-bkp-nfs-2-local<br>in the inventory groups?"}
    GATE -->|no| KEEP["keep capturing here<br>(no export repo exists)"]
    GATE -->|yes| LOOKUP["backup_volume lookup<br>adds the docker name to<br>--volumes-no-backup-required"]
    LOOKUP --> BAUDOLO["baudolo on the manager<br>skips the NFS-backed volume,<br>captures the node-local rest"]
    BAUDOLO --> CHECK3B["DR drill [3b]<br>newest backup-docker-to-local generation<br>must be fresh + non-empty<br>(catches over-exclusion)"]
    EXPORT["svc-bkp-nfs-2-local<br>on the export host<br>rsyncs the export tree"] --> TREE["backup-nfs-to-local/&lt;generation&gt;<br>the single capture"]
    BAUDOLO -.->|"no second copy<br>through the mount"| TREE
    TREE --> RECOVER["files/python/recover.py volume<br>resolves Mountpoint + Options"]
    RECOVER -->|"Options set"| PROBE{"mountpoint -q<br>(ssh for --docker-host)"}
    PROBE -->|unmounted| REFUSE["SystemExit: a restore would land<br>on the node disk and be shadowed<br>on the next mount"]
    PROBE -->|mounted| RSYNC["rsync -aHAX --delete through the<br>mounted export onto the server"]
    DRILL["DR drill [9/9]<br>mounts the export at the volume<br>mountpoint with the volume's own opts"] --> RECOVER
    RSYNC --> VERIFY["marker asserted on the<br>NFS server's disk"]
```

## Features

- **Per-container snapshots:** rsync `--link-dest` snapshots deduplicate unchanged files across runs.
- **Database-aware:** consumer apps seed their connection metadata into a central `databases.csv`, so the same run can dump SQL state alongside the file payload.
- **Live-aware:** containers tagged `stop_required: false` stay running during the dump; others stop briefly and resume.
- **Snapshot-aware:** on a btrfs data root the whole run is captured from one atomic filesystem snapshot with no container stopped; the host is probed before every run and falls back to the live copy when a snapshot would not be faithful.
- **Systemd-driven:** a generated unit fires on the configured schedule (`SYS_SCHEDULE_BACKUP_CONTAINER_TO_LOCAL`), waiting for the other backup/cleanup/repair groups through `sys-lock`, up to `SYS_TIMEOUT_BACKUP_SERVICES`.
- **Self-cleaning:** failed backup attempts are torn down by `sys-ctl-cln-faild-bkps` so a broken run cannot poison the next.
- **Maintenance signal:** every run announces the applications it stops in `/run/infinito/maintenance/backup.json` before the first stop, so another service can hold its tasks back.

## Backup set

One generation of this role plus the inventory restores a stack host, its workspaces included.
The generation holds every docker volume and every database dump of the host: the Semaphore and Keycloak databases, and the volumes of OpenBao, SeaweedFS and Gitea, which carry the workspace resources of requirements 102 to 111.
No second backup of any of them belongs to the set.

Two secrets a restore needs live in no volume, only in the inventory, and MUST be kept beside the generation:

| Credential | Role | Without it |
| --- | --- | --- |
| `access_key_encryption` | `web-app-semaphore` (`meta/secrets.yml`) | every key stored in Semaphore's database stays unreadable, so no task clones its repository |
| `seal_key` | `web-app-openbao` (`meta/secrets.yml`) | the restored OpenBao storage never unseals, so no secret and no transit key is readable |

## Maintenance signal

A live copy stops the containers of the applications that declare `backup.stop_required: true` for a service.
Other services learn about the stop from one document, `/run/infinito/maintenance/backup.json` (`FILE_MAINTENANCE_BACKUP` in `group_vars/all/05_paths.yml`).
baudolo also stops a container whose service declares no `stop_required` at all, but the signal does not list it; a role whose stop matters to a reader declares `stop_required: true`.

It is a JSON object with exactly three fields:

| Field | Content |
| --- | --- |
| `applications` | the ids of the applications this run stops, taken from the services that declare `backup.stop_required: true` (for example `web-app-openbao` and `web-svc-seaweedfs`) |
| `started` | the start of the run |
| `until` | `started` plus `SYS_TIMEOUT_BACKUP_SERVICES` |

Both times are RFC 3339 in UTC with a numeric offset, for example `2026-11-13T02:00:00+00:00`.

Lifetime:

1. `baudolo-snapshot` writes the document right before it hands over to baudolo, so it leads every container stop. A snapshot run stops nothing and lists no application during the whole run.
2. After the run, `ExecStartPost` rewrites it with an empty `applications`; `ExecStopPost` does the same when the run fails.
3. Every write lands by an atomic rename of a file staged in the same directory, so a reader never sees half a document.
4. `/run` is a `tmpfs`: a reboot drops the document, and `/etc/tmpfiles.d/infinito-maintenance.conf` recreates the empty directory at boot.

A reader MUST treat a missing document, an empty `applications` and a document past its `until` as no maintenance, and MUST take the stopped applications from the list instead of assuming a fixed set: Gitea and Semaphore keep running during a copy and appear only once their `stop_required` turns true.
`baudolo-maintenance active --file <document>` (`files/python/baudolo/maintenance.py`, function `active`) is that reader; it prints the applications under maintenance as a JSON list.

A role that sets `services.maintenance.enabled` in its `meta/services.yml` gets `/run/infinito/maintenance` mounted read-only into its containers through `lookup('container_volumes', ...)`; no other role mounts it.
The signal is host-local, so its reader runs on the stack host, and no vhost serves it: unlike `/status.json`, it would publish the platform's backup window.

## Filesystem snapshots

`services.volume-2-local.snapshot_mode` (declared in `meta/services.yml`, overridable
per host from the inventory) decides whether a run uses baudolo's `--snapshot` mode.
**Quote the value** — YAML reads a bare `off`/`no`/`false` as a boolean, and the
deploy asserts on the result.

| value | behaviour |
| --- | --- |
| `auto` | **default.** Probe the host before every run and snapshot when btrfs or zfs is proven safe; otherwise log the reason and copy live. |
| `never` | Never snapshot; always use the live two-pass copy. |
| `btrfs` / `zfs` | State the kind instead of reading it from the mount table, and abort the run when the host cannot deliver it. Every check below still runs — only the "which filesystem is this" lookup is skipped. |

```mermaid
flowchart TD
    START["ExecStart: baudolo-snapshot --mode &lt;mode&gt; -- baudolo ..."] --> MODE{"mode"}
    MODE -->|never| LIVE
    MODE -->|auto| LOOKUP["read the data root's fstype from the mount table<br>auto accepts btrfs and zfs"]
    MODE -->|"btrfs / zfs (stated)"| FS
    LOOKUP --> FS["checks for that kind, e.g. btrfs:<br>data root is a subvolume root,<br>parent writable and on the same filesystem,<br>no subvolume inside the volume tree"]
    FS --> GUARD["volume guard:<br>every volume uses the local driver,<br>declares no Options of its own,<br>sits under the data root,<br>has nothing mounted inside"]
    GUARD --> OK{"all clear?"}
    OK -->|yes| REAP["remove .baudolo-* leftovers<br>a killed run left behind"]
    REAP --> SNAP["baudolo --snapshot &lt;kind&gt; --snapshot-subject &lt;data root&gt;<br>one frozen tree for the whole run<br>no container stopped, one rsync pass"]
    OK -->|"no, mode auto"| LIVE["baudolo without snapshot flags<br>live two-pass copy, reason logged<br>as 'baudolo-snapshot: live copy, ...'"]
    OK -->|"no, mode stated"| ABORT["exit 2, the unit fails<br>stating the kind rules the live copy out"]
    SNAP --> GEN["one generation under<br>&lt;backups_dir&gt;/&lt;sha256(machine-id)&gt;/..."]
    LIVE --> GEN
```

### What a host's partition layout decides

Only the mount that carries the docker data root matters. A btrfs partition
elsewhere on the host changes nothing — the probe never looks at it.

```mermaid
flowchart TD
    START["mount carrying the data root<br>(docker info --format '{{.DockerRootDir}}')"] --> FS{"its fstype"}
    FS -->|"ext4 / xfs / anything else"| LIVE["live two-pass copy<br>no conversion, no snapshot"]
    FS -->|btrfs| WHERE{"how is the data root carried?"}
    WHERE -->|"a directory on a btrfs filesystem<br>e.g. / is btrfs, /var/lib/docker is a dir"| CARVE["the deploy carves it into a subvolume<br>snapshots work"]
    WHERE -->|"already its own subvolume,<br>including a partition mounted at the data root"| READY["nothing to do<br>snapshots work"]
    WHERE -->|"a plain directory mounted at the data root,<br>e.g. a docker volume"| LIVE
    FS -->|zfs| DATASET{"is it a dataset mountpoint?"}
    DATASET -->|yes| READY
    DATASET -->|"a directory inside a dataset"| LIVE
```

A dedicated disk mounted straight onto `/var/lib/docker` needs no special layout:
baudolo carves its snapshot **inside** the subject, as `<data root>/.baudolo-<tag>`,
so source and destination are always on the same filesystem. Placing it beside the
subject would fail with `EXDEV` exactly on that layout, since the parent directory
then belongs to a different filesystem.

The probe runs inside the systemd unit, not at deploy time, because the set of
docker volumes changes between deploys and a volume added afterwards would be an
empty stub inside a snapshot. It refuses unless all of the following hold for the
docker data root reported by `docker info`:

- it is a btrfs subvolume root or a zfs dataset mountpoint;
- the matching `btrfs` or `zfs` command is installed and the run is root;
- for btrfs, the data root is writable and no directory in the volume tree is a
  subvolume of its own;
- for zfs, `snapdir` is not `disabled`, no child dataset sits inside the volume
  tree, and the process runs in the init mount namespace;
- every docker volume uses the `local` driver, declares **no** `Options` of its
  own, sits under the data root, and has nothing mounted inside it.

The `Options` rule is what keeps a swarm host with NFS-backed volumes on the live
copy (see [NFS-backed volumes](#nfs-backed-volumes)): such a volume is a separate
filesystem, so a snapshot of the data root would capture it as an empty directory
and the backup would succeed while holding nothing. The declaration is checked
rather than the mount table, because docker mounts those volumes lazily and
unmounts them when the last container stops.

`auto` is advisory and never fails the unit — every refusal is logged to the
journal as `baudolo-snapshot: live copy, <reason>`, so check there if a host you
expect to snapshot does not. A stated `btrfs`/`zfs` fails the unit instead, which
is the point of stating it. Before every snapshot the launcher also removes the
`.baudolo-*` leftovers a killed run leaves inside the data root.

To make snapshots possible on a host that refuses them, give the docker data root
its own btrfs subvolume and install `btrfs-progs`.

## NFS-backed volumes

When a host runs Docker Swarm with NFSv4-backed shared volumes
(see [svc-storage-nfs-server](../svc-storage-nfs-server/) and
[svc-storage-nfs-client](../svc-storage-nfs-client/)), this role
**does not capture them** - provided some host is in the
[svc-bkp-nfs-2-local](../svc-bkp-nfs-2-local/) inventory group. The
lookup checks that group, not whether the role's last run actually
succeeded, so a cluster whose export repository has never been deployed
keeps that assumption unverified. The `backup_volume` lookup asks the same `swarm_nfs_backed()`
predicate that drives the compose rewrite (`utils/storage/nfs.py`) and
hands every export-backed volume to baudolo's
`--volumes-no-backup-required`. Their single capture is then the export
host's repository, which reads the same bytes from the server's own
filesystem - no NFS round trip, no second copy racing the `link-dest`
target.

The export-side role enters a play by inventory group membership alone,
and `svc-storage-nfs-server` ships a variant that runs without it, so the
exclusion is gated on that group being populated: without it every volume
stays in this role's capture rather than losing both. Volumes of
manager-pinned roles, of roles forcing a non-swarm `compose_mode_force`,
and entries that opt out with `nfs: false` stay node-local and stay
covered here; compose mode is untouched.

Restore procedure for an NFS-backed volume: either restore the export
subdirectory via `svc-bkp-nfs-2-local`'s `recover.py`, or run this
role's `recover.py volume` while something holds the volume mounted -
it refuses an unmounted backing store, because the rsync would land on
the node disk under the bare mountpoint and be shadowed by the real
export on the next mount. The DR drill proves the mounted path once
per swarm run: it mounts the export at the volume's mountpoint with
the volume's own driver options, restores through it, and asserts the
marker on the server's disk.

## Database HA on Swarm

When a database engine lists more than one host in its inventory group, every host holding one of its instances runs this unit, and `databases.csv` is copied from `STACK_HOST` to each of them. The unit starts baudolo through `baudolo-ha-gate`:

- It asks each local Postgres instance (Patroni `GET /primary`) and each local MariaDB or OpenLDAP instance (elector `GET /writer`) whether it is the primary or writer.
- The data volume of every local instance that is not is passed to `--volumes-no-backup-required`, so replicas are neither dumped nor copied. A failover moves the backup with the primary.
- When a Postgres or MariaDB primary's volume carries no SQL dump in the new generation, the unit fails and the file copy baudolo fell back to is deleted. A live file copy of a database volume is not a backup. OpenLDAP has no baudolo dump, so its writer's volume is copied as files, as in the standalone form.
- When an instance cannot be asked, its volume is left out, everything else on the host is backed up, and the unit still fails and names the instance. That generation holds no backup of it and loses its stamp `directory_stemp.json`, so the [clean-up](../sys-ctl-cln-bkps/README.md) keeps the last whole generation and `recover full` names it.
- Redis and etcd are not backed up.

`svc-bkp-remote-2-local` pulls from every instance host in addition to its configured `backup_providers`.

Before migrating an engine from standalone to HA, the deploy starts this unit on `STACK_HOST`, waits for it and aborts when it fails. A restart-requiring change in the HA form does the same on the primary's host through `roles/sys-svc-compose/tasks/utils/db/pre_change_backup.yml`.

After a migration, a health gate requires exactly one reachable primary or writer behind the write endpoint. If it fails before the new instances have joined, follow the runbook `The health gate fails during a migration` in the README of the engine. Restore damaged data from the pre-migration backup. Going back from HA to standalone in place is not supported; restore a backup into the standalone form instead.

## Recover

A whole server, after a broken update or a total loss: [Restore.md](Restore.md) is one page to follow step by step. `files/python/check_generation.py` says yes or no whether a generation is complete.

### A stack host with workspaces

The order follows the [backup set](#backup-set):

1. Restore the inventory with `access_key_encryption` and `seal_key` and deploy the stack, so the engines run.
2. Stop the consumers, restore the volumes and replay the databases of one generation, as the sections below describe.
3. Start the stack: OpenBao unseals with the inventory's seal key and Semaphore reads its stored keys with the access key encryption key.
4. Run `workspace apply` for every workspace project in Semaphore. Some files live on the host outside the volumes: the runner compose projects and token files, `identities.d` of SeaweedFS and the egress lists. `apply` rebuilds them from Semaphore's database and OpenBao and keeps every token and key those hold, as a second `apply` always does.

The deploy drill proves this order in its workspace pass (`tests/e2e/cli/README.md`).

### The databases of a generation

A generation stores this role's databases as sql dumps, not as a file tree
(`--only-sql`), so they are restored by their own step:

```
recover.py --databases <backups>/<machine-hash>/backup-docker-to-local/<generation>
```

or, through the chain, `python3 -m cli.administration.recover database <generation> localhost`.

**A dump needs a running engine.** It is replayed through `docker exec`, so
unlike a file tree it cannot be restored onto a bare host. After a total loss
the order is: deploy the stack, stop the consumers, replay, start them again.
The step names which of the two states is missing — a stopped container that
only needs starting, or no container at all.

It replays every single-database dump with `baudolo-restore <engine> --empty`,
the password on stdin (`--db-password-stdin`) rather than on the command line.
Since baudolo 8 a dump is gzip-compressed and named `<db>.backup.sql.gz`; a
generation written before holds `<db>.backup.sql` and is found and replayed the
same way. A dump present under both names stops the replay before anything is
dropped, because nothing can tell which of the two is the one to restore.
Two rules make it safe rather than convenient:

1. **The consumers must be down.** `--empty` pre-cleans the schema in one psql
   session and replays in the next; a booting consumer recreates the schema in
   between and the dump's own `CREATE TABLE` then fails. The replay checks the
   consumer's compose project and refuses while anything of it runs.
2. **The engine is read, not guessed.** It comes from the service key in the
   consuming role's `meta/services.yml`, the same value that fed the backup
   seed, resolved through `utils/recovery/databases.py`. A dump whose engine no
   role claims aborts the run instead of being replayed with an assumption.
3. **The version has to fit.** The dump states which server it came out of, in
   its own header — `-- Dumped from database version 17.11` for postgres,
   `-- Server version\t11.8.8-MariaDB` for mariadb. That is compared against
   the running engine before the pre-clean touches anything. Restoring forward
   across a major version is the upgrade path and stays allowed; backward is
   refused, because a newer dump uses syntax an older server rejects and the
   schema would already be dropped by then. The version is deliberately not
   kept in `databases.csv`: that file is written at seed time and would state
   the version deployed back then, not the one the dump came from — and a
   generation copied to another host carries its header along, a csv row does
   not.

Cluster dumps (`database = '*'`) go through `baudolo-restore cluster` with the
superuser of the instance's cluster row in `databases.csv`, before the
single-database dumps. A cluster dump without that row, or with a consumer of
any database it recreates still running, aborts the run before anything is
replayed. Database mode is local-only — the credentials live in the target
host's own `databases.csv`.

A database volume of this host that the generation holds no copy of fails the
step with exit 1, naming the volume, once every dump the generation does hold
is replayed. baudolo leaves a volume whose backup failed out of the generation
and out of its manifest, so the step asks the host which database volumes
exist: the `<entity>_database` volume of every app with a database and the
volumes of the `svc-db-*` providers. A database volume held as a file copy,
such as a provider no app consumes, comes back through its volume step and is
not reported.

### A single volume

Run `files/python/recover.py` on the backed-up host to restore one volume's files:

```
recover.py <backups>/<machine-hash>/backup-docker-to-local/<generation>/<volume>/files <volume>
```

1. Stop the consuming project (`docker compose down` / `docker stack rm <stack>`).
2. Run the script; it first starts the role's deployed backup unit (a fresh differential baudolo generation of every volume and database), resolves the volume's mountpoint and mirrors the snapshot into it (`rsync -aHAX --delete`). `--no-safety-backup` skips the unit run when the target holds nothing worth saving.
3. Restore the databases with the `--databases` mode above **while the project is still down**, then start it again; on swarm, NFS-backed volumes are restored via `svc-bkp-nfs-2-local`'s `recover.py` instead (see below).
