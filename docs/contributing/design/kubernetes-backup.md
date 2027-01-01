# Backup and Restore on Kubernetes 💾

**Status: decided, 2026-12-28.** Way A, without encryption at rest, and with a token of 30 days for a customer's cluster.

A server that is lost takes the volumes and databases of its apps with it.
This page compares the three ways to keep a copy outside of the cluster.

## What every way has to respect 📐

- The own cluster keeps a volume on the disk of one server (`local-path`). A customer's cluster brings its own storage and gives no access to its servers.
- The deploy account may create Jobs, change Deployments and run commands in a pod. It may not create a pod, a namespace or anything that runs as root.
- A database that writes while its files are copied gives a copy that may not start. It needs a dump, or it has to stand still.
- Passwords live in the inventory, not in the backup. A restore always needs both.

## The three ways 🛣️

**A. Copy to the deploying host, and a host outside fetches it (chosen).**
A new role `svc-bkp-kubernetes-2-local` runs every night on `STACK_HOST`.
It stops an app, reads each volume through a short Job in the namespace of the app, dumps each database and starts the app again.
A host outside of the cluster then fetches the finished copy with [svc-bkp-remote-2-local](../../../roles/svc-bkp-remote-2-local/), as it does for Compose and Swarm today.

**B. A host outside reads the cluster directly.**
The same program runs on the backup host itself, so there is one copy less.
In the own cluster the firewall has to open the API to that host, and the host has to hold an account that may read every app.

**C. A backup program in the cluster writes to an object store.**
[Velero](https://velero.io/) saves the objects and volumes of the cluster into an S3 store that somebody outside runs.
It is a new program with a new account, and its agent mounts the disks of every server as root.

```mermaid
flowchart LR
    subgraph cluster["Cluster"]
        V[("Volumes")]
        D[("Databases")]
    end
    subgraph stack["STACK_HOST"]
        G["Generation<br>only root reads it"]
    end
    subgraph outside["Host outside of the cluster"]
        R["Fetched generation"]
    end
    S3[("Object store")]

    V -->|"A: Job + tar"| G
    D -->|"A: dump"| G
    G -->|"A: fetched over SSH"| R
    V -.->|"B: over the API"| R
    D -.->|"B: over the API"| R
    V -.->|"C: agent on every server"| S3
    R ==>|"restore: copy back, then recover.py"| G
    G ==>|"restore: Job + tar, replay"| V
```

## Side by side ⚖️

| Question | A: copy, then fetch | B: read from outside | C: Velero |
|---|---|---|---|
| What is saved | Every volume as files, PostgreSQL and MariaDB as a dump, the databases of a central engine one by one, the central OpenLDAP as one directory | The same | Every volume as files, databases only with a hook per app, and all objects with their passwords |
| Where it goes | Disk of `STACK_HOST`, then the host outside | Host outside | Object store |
| Who may read it | Root on both hosts. The account that fetches may read the copy, but not change it | Root on the host outside, and everyone who gets hold of its account reads every app live | Everyone with the key of the store. The files are encrypted, the objects are not |
| A taken over cluster | Cannot delete the copies outside, because it holds no key for them | Cannot delete them either | Can delete them, unless the store forbids it |
| How a restore works | Deploy the inventory, bring one generation to `STACK_HOST`, run `recover.py` | Deploy the inventory, run the same program on the host outside | Install Velero, restore, then deploy, which finds objects it did not write |
| What it costs | Room for all data on `STACK_HOST` and again outside. No new program or account | Room once. A port of the API opens | A store, a new program to keep up to date, and an exception from "no pod runs as root" |
| Interruption | An app is away while its volumes are read | The same | None with storage snapshots, which `local-path` does not have |
| `STACK_HOST` or the target is full | What does not fit beside a reserve is not saved, the rest is, every older generation stays, and the run raises the alarm | The same on the host outside | The run is marked as failed, somebody has to watch it |
| An app server is gone | Its volumes on `local-path` cannot be read. The other apps are saved, the run fails and names the missing volume, older generations stay | The same | The same |
| `STACK_HOST` is gone | The host outside holds the last fetched generation. A new `STACK_HOST` gets it back | No loss of backups | No loss of backups |

## Why way A ✅

It is the only one that needs no new program, no new account and no new open port, and it works the same on the own cluster and on a customer's cluster.
Fetching, retention and the alarm exist and are in use.
The way can be undone: the format of a generation is plain files and dumps, and B can later read and write the same format.

Its price is the disk of `STACK_HOST`.
A file that did not change is stored once for all generations, and the run always leaves a reserve so that the kubelet never throws out apps because of a backup.

## Rules 📏

- **Nothing is left out in silence.** Every volume claim of every deployed role is saved, unless its role declares `backup: false` in `meta/volumes.yml`. The run names what it left out.
- **An app stands still while its files are read,** unless its service declares `backup.stop_required: false`. It starts again even when the copy fails.
- **A database that has a dump is not copied as files.** A dump without its closing line fails the run.
- **An engine is saved by its databases, never by its files.** The volumes of a PostgreSQL or a MariaDB that runs on three servers are left out by name, and the run asks the writer which databases exist. Each of them has a dump, or the run fails and names it. The ones the engine itself, a restore or the command test made are listed below `left_out`. The run asks with the login of the administrator, but calls no function that an app has put into its database. A MariaDB database that holds a view or a trigger of another login fails its backup, because the restore could not bring that one back.
- **A restore touches one database.** It fills a new one beside the old one with the rights of the owner, and swaps the two in one transaction. MariaDB has no such transaction and cannot rename a database, so there one statement moves every table, and the views, routines, triggers and events follow. The app stands still until all of that succeeded. The swap is a call of its own, sent only after the first one reported success, because a program in a pod goes on when its caller is gone. SQL from a backup never runs as the administrator of the engine, so the restore refuses a database that an administrator owns before it stops an app. The restore knows no password of an app: PostgreSQL lets the local administrator sign in as the owner, and in MariaDB `SET SESSION AUTHORIZATION` turns the session into one of the owner, with no way back. A client that would connect again as the administrator is told not to.
- **A restore of the directory replaces the whole directory.** The dump is loaded beside the old one on one instance. A call of its own makes it the directory of the cluster, sent only after the load reported success, and only while the cluster still uses the directory the restore began with. No instance founds a directory by itself, so a restore is also the only way back after the loss of all disks.
- **Both ends compare a checksum** of each stream of files and of each replay, so a connection that breaks off is never taken for a complete volume.
- **A run that saved nothing fails,** and leaves no generation behind.
- **The newest generation without a failed part is never cleaned up,** and neither is the one that is being restored.
- **The own cluster needs a host outside.** The deploy refuses the role when the inventory names no host that fetches, unless the administrator states that another installation does it.

## What is decided 🗳️

1. Way A.
2. The copies are not encrypted at rest, as under Compose and Swarm. Root on both hosts can read them.
3. The token for a customer's cluster lives 30 days, and its administrator renews it by hand. A run fails loudly before the token ends.

An app is away during the nightly copy. Without storage snapshots the only other choice is a copy that may not be consistent.

## Open limits ⏳

- Each night reads every volume in full, because only changed files are stored but all of them travel. Large volumes need a transfer that sends only the changes. Three small apps with 20 MiB took 23 seconds in a test cluster, most of it for stopping and starting.
- The dump of a central database is as old as the last run. A copy of the changes since then (WAL) needs an object store, see way C.
- When `STACK_HOST` dies during a run, the app that stood still stays stopped until the next run. A unit that starts it at boot needs a change to `sys-service`, which installs one unit per role.

## See also 🔎

- [Deployment Modes](deployment-modes.md)
- [svc-bkp-volume-2-local](../../../roles/svc-bkp-volume-2-local/)
