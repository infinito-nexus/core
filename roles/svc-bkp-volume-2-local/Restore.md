# Restore a Whole Server 🛟

One path for two cases: an update that broke halfway, and a server that is lost.
It brings back the state of one backup. **Everything written after that backup is gone.**

- For one server that runs with docker compose. It does not cover a swarm, nor a host with the role `svc-opt-ssd-hdd`, whose volumes lie on a second disk.
- Run every block as root, in this order, and wait for its end. Do not skip a step.
- Do not repair a converted database, PostgreSQL cannot go back to an older version. Did only the conversion of the shared PostgreSQL fail, on btrfs or XFS? Then a copy from right before it lies beside the volume, see "Rollback" in [Upgrade.md](../svc-db-postgres/Upgrade.md). In every other case the backup is the way.

Set these names first, and again in every new terminal:

```bash
BACKUP=/var/lib/infinito/backup
KEEP=/root/keep
CSV=/var/lib/infinito/secrets/databases.csv
HOST=$(sha256sum /etc/machine-id | cut -c 1-64)
DOCKER=$(docker info --format '{{.DockerRootDir}}')
```

## Before the Update: Keep One Good Backup 📦

Do this in one terminal while everything still runs, right after the last backup of the old release.

1. Take the newest backup and ask whether it is complete. The first two lines fetch the check from the new release, run them in the checkout of this repository. Go on only when it says `YES`.

   ```bash
   git fetch --tags
   git show v18.0.0:roles/svc-bkp-volume-2-local/files/python/check_generation.py > /root/check_generation.py
   GEN=$(ls -d $BACKUP/./$HOST/backup-docker-to-local/2* | tail -n 1)
   python3 /root/check_generation.py $GEN $CSV
   ```

   With `NO` it names what is missing. When a volume or a database is left out on purpose, add `--skipped NAME NAME`.

2. Put this backup alone into a folder. The deploy of a new release makes its own backup first, and a restore always takes the newest one it finds. The last two lines are for hosts with the role `svc-bkp-secrets-2-local`.

   ```bash
   mkdir -p $KEEP
   rsync -aHAX --relative $GEN $KEEP/
   SECRETS=$(ls -d $BACKUP/./$HOST/backup-secrets-to-local/2* | tail -n 1)
   rsync -aHAX --relative $SECRETS $KEEP/
   ```

3. Copy `$KEEP` and the inventory to another machine, as root on both sides, or the owners of all files are lost. The second command prints nothing when the copy is whole.

   ```bash
   rsync -aHAX --numeric-ids $KEEP/ root@<other machine>:keep/
   rsync -aHAXn --numeric-ids --checksum --delete --itemize-changes $KEEP/ root@<other machine>:keep/
   ```

   The folder holds passwords, keys and personal data. Use an encrypted disk of your own, and delete all copies when you no longer need them.

**The update already broke and there is no `$KEEP`?** List the backups, choose the last one of each kind from before the update began, then run point 2 without the line `SECRETS=$(…)`: the newest one may come from the new release. Its dumps must end in `.sql`. Dumps in `.sql.gz` come from the new release: choose an older backup. The check cannot say `YES` any more.

```bash
ls -d $BACKUP/./$HOST/backup-docker-to-local/2*
GEN=<the line you chose>
ls $GEN/*/sql
ls -d $BACKUP/./$HOST/backup-secrets-to-local/2*
SECRETS=<the line you chose>
```

## The Way Back ↩️

On a new server, bring the inventory and the folder there with `rsync -aHAX --numeric-ids root@<other machine>:keep/ $KEEP/`, then start with step 3.

1. **Stop everything.** The timers would start apps and backups again.

   ```bash
   systemctl stop '*.infinito.nexus.timer' '*.infinito.nexus.service'
   docker ps -q | xargs -r docker stop -t 300
   docker ps -aq | xargs -r docker rm
   ```

2. **Set all volumes aside.** Nothing is deleted. It takes no time and no space, unless the volumes lie on a disk of their own: then it copies them. Stop when the last line ends with an error.

   ```bash
   ASIDE=$DOCKER/volumes-aside-$(date +%Y%m%d%H%M%S)
   mkdir $ASIDE
   find $DOCKER/volumes/ -mindepth 1 -maxdepth 1 -type d -exec mv -t $ASIDE {} + && docker volume ls -q | xargs -r docker volume rm
   ```

3. **Deploy the old release with the old inventory**, the one from before the update. It installs every app empty and creates the database accounts.

   ```bash
   git checkout v17.0.0
   make install
   infinito administration deploy dedicated <inventory file> --password-file <password file>
   ```

4. **Stop everything again and start only the databases.** Repeat the last line until it shows no `starting` any more.

   ```bash
   systemctl stop '*.infinito.nexus.timer' '*.infinito.nexus.service'
   docker ps -q | xargs -r docker stop -t 300
   ls -d $KEEP/*/backup-docker-to-local/*/*/sql | xargs -n 1 dirname | xargs -n 1 basename | xargs -I @ docker ps -aq --filter volume=@ | sort -u | xargs docker start
   docker ps
   ```

5. **Create what the restore stumbles over**: volumes the deploy did not create, and an empty database for each PostgreSQL account that is not named like its database. The message `already exists` is fine. The empty databases may stay, but a later check names them with `NO`: add them to `--skipped`.

   ```bash
   find $KEEP/*/backup-docker-to-local/* -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | xargs -n 1 docker volume create
   awk -F';' '$1 == "postgres" && $2 != "*" && $3 != $2 {print $3}' $CSV | sort -u | xargs -r -n 1 docker compose -p postgres exec -T postgres createdb -U postgres
   ```

6. **Restore, once.** It takes the files first, then the databases, then the secrets. The first command only shows what it will do. The second does it and must end with exit code 0.

   ```bash
   infinito administration recover full $KEEP localhost --no-safety-backup --preview
   infinito administration recover full $KEEP localhost --no-safety-backup
   ```

7. **Start everything**, then run the deploy of step 3 once more. It starts the timers and checks every app.

   ```bash
   docker ps -aq | xargs docker start
   ```

8. **Look.** Sign in to every app and open an old file and an old entry. Delete the folder `volumes-aside-…` only days later.

## When It Stops 🧯

**Never run step 6 a second time over a filled database.** The second run empties the database first and then stops at large objects or at own PostGIS rows. Correct the cause, then start again at step 1. Release 17.0.0 stops at the first error, and the files come before the databases: where the table names step 6 again, no database is filled yet.

| Message | Cause | What to do |
| --- | --- | --- |
| `volume inspect … returned non-zero` | a volume of the backup is not on the host | step 5, first command, then step 6 |
| `FATAL: database "<account>" does not exist` | the account is not named like its database | start again at step 1, and run the second command of step 5 |
| `still runs …; … stop it first` | an app is up | step 4, then step 6 |
| `duplicate key value …` | the database was not empty | start again at step 1 |
| `<database>.backup.sql` is missing | the folder holds a backup of a newer release | put the right backup alone into `$KEEP`, then step 6 |
| `could not find the database system` | the old PostgreSQL runs on converted data | start at step 1 |

## What Does Not Come Back 🕳️

- Procedures, functions and events of MariaDB, and the old row versions of its system-versioned tables.
- Named pipes and sockets in volumes. A program makes its socket again when it starts.

## Time ⏱️

Seconds per gigabyte, measured once with half a gigabyte of each kind on a machine with 4 processors and a fast disk. A server with a slower disk needs a multiple. For databases, a gigabyte means the size of the plain dump, `ls -lh $KEEP/*/backup-docker-to-local/*/*/sql`.

| Kind | Backup, 17.0.0 | Restore, 17.0.0 | Backup, 18.0.0 | Restore, 18.0.0 |
| --- | --- | --- | --- | --- |
| PostgreSQL | 5 | 14 | 41 | 20 |
| MariaDB | 13 | 41 | 41 | 57 |
| Files | 3 | 2 | 3 | 2 |

The dumps of 18.0.0 are compressed, which costs the time and halved their size here. The two deploys and the copy to the other machine come on top.
