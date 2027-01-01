# Backup Kubernetes

## Description

[Kubernetes](https://kubernetes.io/) is an open platform that runs containers on a group of servers. The data of its apps lies in persistent volumes and in databases.

## Overview

This role saves the volumes and databases of every app that runs in the cluster on a schedule, onto the disk of the host that deploys it.
Each run stores one generation under `<backups>/<machine-hash>/backup-kubernetes-to-local/<generation>/`, and a file that did not change is stored once for all of them.

Deploy the role on `STACK_HOST`: the host of [svc-k8s-api](../svc-k8s-api/) for a customer's cluster, or the first host of [svc-k3s-server](../svc-k3s-server/) for the own one.
It needs no program and no account in the cluster beside those of the deploy.
In the own cluster `STACK_HOST` is one of the servers, so the deploy refuses the role until a host outside of `svc-k3s-member` fetches the copies with [svc-bkp-remote-2-local](../svc-bkp-remote-2-local/).
Set `services.kubernetes-2-local.fetched_elsewhere` to `true` when another installation fetches them.
The [design page](../../docs/contributing/design/kubernetes-backup.md) compares the ways that were possible.

## Schema

```mermaid
flowchart TD
    TIMER["systemd timer<br>SYS_SCHEDULE_BACKUP_KUBERNETES_TO_LOCAL"] --> LOCK["ExecStartPre: sys-lock"]
    LOCK --> APP["For each app: stop it, except its database"]
    APP --> DUMP["Dump each database in its own pod,<br>a central one in the pod of the writer"]
    DUMP --> JOB["Read each volume through a Job<br>with the user of the app"]
    JOB --> START["Start the app again"]
    START --> REST["Dump each central database<br>that no app had dumped"]
    REST --> TREE["Generation with manifest.json"]
    TREE --> PULL["svc-bkp-remote-2-local fetches it"]
    START -->|"something is missing"| ALARM["exit 1<br>OnFailure alarm"]
    KILLED["ExecStopPost: --resume"] -->|"after a run that was killed"| START
```

## Features

- **Nothing is left out in silence:** every claim in the namespace of a deployed role is saved. `backup: false` in `meta/volumes.yml` and `backup.disabled: true` in `meta/services.yml` leave one out, and the manifest names it.
- **The central PostgreSQL and MariaDB:** each database of [svc-db-postgres](../svc-db-postgres/) and [svc-db-mariadb](../svc-db-mariadb/) is saved with the app it belongs to, as `<role>/<engine>_<database>`. One that belongs to no app of the inventory is saved with the role of the engine, for example as `svc-db-postgres/postgres_<database>`. The run asks the engine for its list of databases, so one without a dump fails the run by name. The volumes of the instances are left out, because files of a running instance are no backup.
- **The central OpenLDAP:** [svc-db-openldap](../svc-db-openldap/) is saved as one dump of the whole directory, with the users, their passwords, the groups and the settings the apps share, as `svc-db-openldap/openldap_directory`. No app is stopped for it. The volumes of the instances are left out.
- **A lost server stops no backup:** before each dump of a central database the run waits up to `start_seconds` until an instance answers as the writer.
- **Loud failures:** a run that saves nothing, misses a volume, gets a dump without an end, finds no room or finds a volume gone that the generation before it holds ends with 1. What it did save is kept, and older generations stay as they are.
- **Nobody else changes a backup:** the folder of the backups belongs to root, and the account that fetches them may only list it. A generation that another account made is neither used nor restored. A backup that you copied to another place comes back only when root owns every folder above it and nobody else can put something else in its place, and never through a link. A folder like `/tmp` above it is accepted, because others may write there, but not rename or replace what is not theirs. When the folder of the backups itself belongs to another account, the run fails and names it until it is moved away.
- **No app gets lost in silence:** an app that left the inventory and still runs in the cluster fails one run by name. After that the manifest lists it below `left_out`. When the account has no right to it any more, the output names it once and no run fails.
- **Late is not lost:** an app that is saved but does not start again in time ends the run with 1 too. The manifest lists it below `late`, and the generation counts as complete.
- **Room for the server:** a volume that does not fit beside the last `reserve_percent` of the disk is not saved, and its unfinished part is removed.
- **No wait without an end:** `answer_seconds`, `start_seconds` and `copy_seconds` limit each call, each pod and each copy.
- **No program goes on alone:** a program in a pod ends when the backup or the restore stops waiting for it. So a dump that nobody takes any more keeps no table locked, and a restore that was given up changes nothing later. What such a program leaves to process 1 of the pod must end with 0 or 1, because PostgreSQL restarts when a child it does not know ends any other way.
- **Private copies:** only root enters a generation.
- **The app comes back:** it starts again after a failed copy, and the unit starts what a killed run left stopped.

## Limits

- Every volume travels in full each night, because only the storage on the disk is shared between generations.
- The account that fetches the backups owns the folders above theirs. When it moves them away, the next run starts anew, and only the missing older generations show it.
- An app is away while its volumes are read. `backup.stop_required: false` on a service keeps it running.
- A host that dies during a run leaves the app stopped until the next run, or until `script.py settings.json --resume`.
- The run uses the access file of the last deploy. It refuses to stop an app when the token in it ends before the app would surely run again, so the administrator of a customer's cluster renews the token by hand before its 30 days are over, and deploys.
- An app that runs as root through `rights.exception` cannot be saved, because the exception does not cover the pod that reads its volumes.
- A deploy starts a backup first once one exists, and one app that cannot be saved ends it for all of them. `--skip-backup` goes past that.
- A volume that the cluster lost fails one run. After that the manifest lists it below `left_out` as long as an older generation holds it, and [sys-ctl-cln-bkps](../sys-ctl-cln-bkps/) may delete that generation. A central database that a deployed app needs is different: every run fails by name until the app has it again, also when no older generation holds it.
- A file that the user of the app cannot read fails its volume.
- A restore gives every file to the user of the app. Extended attributes, the time of a symbolic link and the rights of the top folder of a volume do not come back.
- The dump holds one database without settings that `ALTER DATABASE` made.
- A server that is lost during a dump fails that dump. The run names the database and ends with 1, and the next run makes the dump again.
- An app has one database in a central engine. A second one that somebody made for it is saved with the engine, for example below `svc-db-postgres`, and does not come back with the app.
- MariaDB cannot rename a database. So a restore of a MariaDB that an app brings itself first puts the SQL beside the data, which needs as much room in the volume, and a second call replays it in place. When this second call breaks off, the database stays incomplete until the restore runs again.
- The answer of a long restore can get lost between two servers of the cluster. The program in the pod therefore keeps its result for a day in the memory of the pod, and the run asks for it until it has one. A run says `FAILED` only when the pod says so or does not answer any more. The answer of the last step, which exchanges the old database for the new one, is not kept this way.
- A restore that broke off can leave its unfinished copy beside the database. The next restore of this database removes the copy, and no backup saves it.
- A dump of a central database holds no logins: the deploy makes them from the inventory. The extensions of a PostgreSQL database come back in the schema `public`, without rows that somebody added to their tables. A database with an extension in another schema fails the run by name.
- The replay of a central database runs with the login of its owner, so an object that belonged to another login belongs to the owner afterwards. A right that only another login could give stops the replay, and the old database stays. A database that an administrator owns is saved, but no restore replays it: the restore refuses it before it stops an app.
- A database of the central MariaDB in which a view, a trigger, a routine or an event belongs to another login than that of the app fails the run by name, because the replay could not give it back.
- A central MariaDB moves all tables of the new copy in one step, and brings its views, routines, triggers and events right after it. When the tables cannot move, the old ones stay with their triggers and views. When the second call breaks off after the move, because the server of the writer is lost, the database lacks a part of them until the restore runs again. The old tables wait in `infinito_replaced_...` until then.
- The dump of the central OpenLDAP is one file for all apps, so no app gets its own part of the directory back alone.
- The central Redis is not saved, as under Compose and Swarm: it holds caches and queues.
- [sys-ctl-cln-bkps](../sys-ctl-cln-bkps/) keeps the newest generation and the newest one without a failed part. When every generation lacks something, only the newest one is safe from it.

## Recover

Run the shipped program as root on `STACK_HOST`, while the apps are deployed:

```bash
cd /opt/scripts/systemctl/svc-bkp-kubernetes-2-local
python3 roles/svc-bkp-kubernetes-2-local/files/python/recover.py settings.json <generation> [<role>...]
```

1. It refuses a generation that lacks a volume of an app you want back, because the backup failed or because the cluster had lost the volume before, and an app with a saved volume that the cluster does not have any more. `--incomplete` brings back what is there and names the rest. A volume that a Deployment of the app in the cluster mounts is never left out: deploy the app first.
2. It starts the backup unit of the role. `--no-safety-backup` skips that when the cluster holds nothing worth saving.
3. It compares the saved files and dumps of an app with the manifest, stops the app, replaces its volumes and databases, and starts it again. Without a role it does so for every app of the generation.
4. An app with a database in the central PostgreSQL or MariaDB gets this one database back, and the databases of the other apps stay as they are. The new one is filled beside the old one. Once it is complete, a second call puts it into the place of the old one. The program sends this call only after the first one reported success, so a restore that breaks off before it leaves the old database as it was, also later. A PostgreSQL that an app brings itself is replaced in the same way. Name `svc-db-postgres` or `svc-db-mariadb` to bring back the databases that belonged to no app.
5. The central OpenLDAP comes back with `svc-db-openldap` as the role, or with every app of the generation. The program loads the whole directory into one instance, beside the old directory. Only after that reported success, and all instances still hold the old one, it changes one setting of the cluster. Then the instances restart one after the other: the first one opens the new directory, and the others copy it. A restore that breaks off before this change leaves the old directory in use, and what it had loaded is removed by the next one. Everything written after the backup is lost, also a new user and a new password.
6. An app that did not get all of its data stays stopped, also when the program itself was killed, and the next backup and the next deploy refuse it by name. Remove the cause and run the program again with `--no-safety-backup`, because the first run saved the state from before.

The [administrator guide](../../docs/administration/kubernetes.md#restore-) has the steps for a lost cluster and a lost host.
