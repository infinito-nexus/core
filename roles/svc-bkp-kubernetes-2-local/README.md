# Backup Kubernetes

## Description

A scheduled backup of the volumes and databases of every app that runs in the cluster, onto the disk of the host that deploys it.
Each run stores one generation under `<backups>/<machine-hash>/backup-kubernetes-to-local/<generation>/`, and a file that did not change is stored once for all of them.

## Overview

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
    APP --> DUMP["Dump each database in its own pod"]
    DUMP --> JOB["Read each volume through a Job<br>with the user of the app"]
    JOB --> START["Start the app again"]
    START --> TREE["Generation with manifest.json"]
    TREE --> PULL["svc-bkp-remote-2-local fetches it"]
    START -->|"something is missing"| ALARM["exit 1<br>OnFailure alarm"]
    KILLED["ExecStopPost: --resume"] -->|"after a run that was killed"| START
```

## Features

- **Nothing is left out in silence:** every claim in the namespace of a deployed role is saved. `backup: false` in `meta/volumes.yml` and `backup.disabled: true` in `meta/services.yml` leave one out, and the manifest names it.
- **Loud failures:** a run that saves nothing, misses a volume, gets a dump without an end, finds no room or finds a volume gone that the generation before it holds ends with 1. What it did save is kept, and older generations stay as they are.
- **Nobody else changes a backup:** the folder of the backups belongs to root, and the account that fetches them may only list it. A generation that another account made is neither used nor restored. A backup that you copied to another place comes back only when root owns every folder above it and nobody else may write there, and never through a link. When the folder of the backups itself belongs to another account, the run fails and names it until it is moved away.
- **No app gets lost in silence:** an app that left the inventory and still runs in the cluster fails one run by name. After that the manifest lists it below `left_out`. When the account has no right to it any more, the output names it once and no run fails.
- **Late is not lost:** an app that is saved but does not start again in time ends the run with 1 too. The manifest lists it below `late`, and the generation counts as complete.
- **Room for the server:** a volume that does not fit beside the last `reserve_percent` of the disk is not saved, and its unfinished part is removed.
- **No wait without an end:** `answer_seconds`, `start_seconds` and `copy_seconds` limit each call, each pod and each copy.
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
- A volume that the cluster lost fails one run. After that the manifest lists it below `left_out` as long as an older generation holds it, and [sys-ctl-cln-bkps](../sys-ctl-cln-bkps/) may delete that generation.
- A file that the user of the app cannot read fails its volume.
- A restore gives every file to the user of the app. Extended attributes, the time of a symbolic link and the rights of the top folder of a volume do not come back.
- The dump holds one database without settings that `ALTER DATABASE` made. MariaDB is replaced in place, so a replay that breaks off leaves it incomplete until the restore runs again.
- The central databases on several servers are not covered.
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
4. An app that did not get all of its data stays stopped, and the next backup and the next deploy refuse it by name. Remove the cause and run the program again with `--no-safety-backup`, because the first run saved the state from before.

The [administrator guide](../../docs/administration/kubernetes.md#restore-) has the steps for a lost cluster and a lost host.
