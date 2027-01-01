# 168 - Database Clusters on Kubernetes

## User Story

More than 50 roles need a central database. Each of them can run on Kubernetes only when the databases it needs run there. This requirement brings PostgreSQL, Redis, MariaDB and OpenLDAP as database clusters over three servers, one after the other. Each part is useful alone: once PostgreSQL runs, the apps that only need PostgreSQL can follow.

As an administrator with three servers, I want these four databases to run on Kubernetes and to survive the loss of one server, so that every app keeps its data and works again after five minutes at most.

**State: accepted by the owner on 2026-12-24.** Every time in this file is calculated. The guide of a role names the times that were measured, as [Redis](../../roles/svc-db-redis/README.md#high-availability-on-kubernetes) and [OpenLDAP](../../roles/svc-db-openldap/README.md#high-availability-on-kubernetes) do. When a measurement shows that a time does not hold, only the owner changes it (decision 22).

## Context (2026-12-24)

- Kubernetes is the third way to deploy, beside Compose and Swarm. [Requirement 165](165-kubernetes-deployment-mode.md) describes it, and [pull request 4638](https://github.com/infinito-nexus/core/pull/4638) builds it.
- Requirement 041 builds the same four databases as clusters on Swarm, in [pull request 1346](https://github.com/infinito-nexus/core/pull/1346). This requirement reuses its promises, its code for choosing the writer and its test client.
- On main the roles use PostgreSQL 19, MariaDB 13.1, Redis 8.12.2 and the OpenLDAP of Debian 13. Kubernetes gets the same release lines.
- Five roles declare PostgreSQL extensions on main. Together they need `bloom`, `pg_trgm`, `postgis`, `unaccent` and `vector`. A sixth role creates `pgcrypto` with its own SQL.

### Words used here

| Word | Meaning |
|---|---|
| Server | One of the three machines of the cluster. |
| Pod | The smallest unit that Kubernetes starts, moves and deletes. |
| Control plane | The part of Kubernetes that watches the servers and gives out work. Every server runs it, and one of them leads. |
| Engine | One of the four databases: PostgreSQL, Redis, MariaDB, OpenLDAP. |
| Instance | One running copy of an engine. Each engine has three, one per server. |
| Writer, replica | The one instance that takes writes, and the two that copy from it. |
| Write endpoint | The address that always leads to the writer. |
| Confirmed write | A write that the engine reported to the app as stored. |
| Consumer | An app role that uses an engine. |
| Provider role | The role of an engine, for example `svc-db-postgres`. |
| Operator | A program that runs a database inside Kubernetes. Here the word never means a person. |
| Sentinel | A small program beside Redis. The Sentinels agree on which instance is the writer. |
| Lease | A small Kubernetes object that the writer renews all the time. An instance that has seen it unchanged for 15 seconds may take it and become the writer. |
| K8up | A program that runs backups inside Kubernetes. |
| Backup host | A machine outside the cluster that fetches the finished backups. |
| Planned change | A new image, a changed setting, or emptying a server for maintenance. |

## Decisions

The owner made decisions 1 to 12 before this plan, and accepted 13 to 22 together with it.

1. **The project's own cluster is k3s, and its servers are the inventory group `svc-k3s-member`.** A customer's cluster is the group `svc-k8s-api`. A role runs there only with `modes.kubernetes.enabled: true` in its `meta/services.yml`.
2. **The rendered compose file stays the source for everything that is no database cluster.**
3. **One namespace per role, named like the role.** Names between roles have the form `service.role.svc`.
4. **The network denies by default.** The provider takes the list of its consumers from the service registry.
5. **PostgreSQL runs through CloudNativePG.**
6. **MariaDB and OpenLDAP keep the choice of the writer from requirement 041, with a Kubernetes Lease as the lock.** The MariaDB operator is not used, because its issues 1628 and 2013 are open and the second lets the data of two servers drift apart.
7. **Redis runs through its operator after a pilot.** If the pilot fails, the project's own Sentinel setup of requirement 041 takes its place. The pilot ended on 2026-12-29 without a start of the operator, so the own setup is built; [Part 2](#part-2-redis) says why.
8. **App volumes lie on replicated storage, database volumes on the local disk of their server.** The database cluster copies its data itself.
9. **Secrets are immutable and named by their content.**
10. **After the loss of one of three servers everything is usable again after five minutes at most.**
11. **Tests run on GitHub only, and no servers are rented.**
12. **The four parts can be built one after the other, and each is useful alone.** The order is PostgreSQL, Redis, MariaDB, OpenLDAP.
13. **PostgreSQL and MariaDB lose no confirmed write when one server dies.** The price: while two of three servers are gone, both confirm no write. Redis and OpenLDAP may lose the confirmed writes of 10 seconds. Requirement 041 promises the same for the first two and names the 10 seconds as a target.
14. **An engine has the same release line in all three modes.** Examples are PostgreSQL 19 and MariaDB 13.1. The role names it once, so one set of app tests covers all modes. The last digit may differ, because the images come from different publishers.
15. **The provider role creates the database and the login of an app.** No consumer role gets a file or a setting for Kubernetes because of its database. The entry point `database_init` stays, and `address` and `container` point to the writer.
16. **Backups leave the cluster.** They go to one S3 store outside, with one folder per engine, because a backup inside the cluster dies with it. Redis has no backup, as today. MariaDB and OpenLDAP go another way since 2026-12-28, the one of [Backup and Restore on Kubernetes](../contributing/design/kubernetes-backup.md): the databases of MariaDB as dumps and the whole directory of OpenLDAP are written to the deploying host, and a host outside of the cluster fetches them. So these two need neither the store nor K8up. [Part 3](#part-3-mariadb) describes the way of MariaDB.
17. **A person declares a server lost.** A dead server and a cut network look the same from outside, so no program deletes a database volume on its own. Only an instance that returns may replace its own copy.
18. **Every operator runs twice, on two servers.** The same holds for the backup plugin, because the PostgreSQL operator talks to it. With one copy on the dead server, Kubernetes by default waits about six minutes before it starts another.
19. **A cluster that lacks something is refused before the first change.** This matters most on a customer's cluster. The check may create small test objects and removes them again.
20. **Each add-on is a role of its own with a fixed version.** Add-ons are the operators, the certificate manager and the backup programs. The backup plugin of PostgreSQL belongs to the role of its operator, because both have to run in one namespace. The certificate manager, cert-manager, only secures the connection between these two and has nothing to do with the certificates of the websites.
21. **Nobody can deploy an engine with a single instance.** Compose already serves a single server. A restore may use one for a short time. The inventory group of an engine only says that it is deployed, and Kubernetes picks the servers.
22. **Nobody lowers a target to make a test green.** A missed time makes the job fail, and only the owner changes the number.

## What requirement 165 brings

This requirement builds on these points and does not repeat them. If one of them is missing when a part starts, that part waits for it. Code of requirement 041 that is not on main by then is taken over from its pull request, but only the files that the part needs, and the commit names their author.

- The cluster of three servers, and the same cluster in containers on one GitHub machine for tests.
- The choice of the mode through the groups of decision 1, the namespace per role, and the network. It denies by default, enforces its rules and encrypts the traffic between the servers.
- Applying objects, waiting for them, and Secrets named by content.
- Running a command inside a pod. Many roles do this today with `container exec` and `database_query`.
- Bringing images to the servers, and replicated storage for apps.
- Starting the apps of a dead server on another one in time. By default Kubernetes waits 50 seconds and then five minutes more, which breaks the limit of five minutes on its own. Requirement 165 sets 60 seconds instead of these five minutes, as `KUBERNETES_NODE_LOSS_SECONDS`.
- Releasing the replicated volume of an app from a dead server, see [When a server dies](#when-a-server-dies).
- Upgrading the servers one after the other. The upgrade asks each engine whether its three instances are equal again before it goes on. Each part here builds the answer of its engine.
- The check that the requested memory still fits when one server is gone. Each part here adds two instances of its engine to the count, because the third cannot start while its server is gone.

## How it fits together

An app talks to one address, the write endpoint. It leads to the writer, and two replicas copy from the writer. When the server of the writer dies, a replica becomes the writer and the address leads there.

```mermaid
flowchart TB
    A["📦 App in its own namespace"] -- "🔑 login" --> E["🚪 Write endpoint"]
    E --> W["✍️ Writer on server 1"]
    W -- "📋 copies" --> R1["📖 Replica on server 2"]
    W -- "📋 copies" --> R2["📖 Replica on server 3"]
    E -. "💥 after server 1 dies" .-> R1
    W -- "💾 backup of PostgreSQL" --> S["🪣 S3 store outside the cluster"]
    W -- "💾 backup of MariaDB and OpenLDAP" --> H["🖥️ Deploying host, then a host outside"]
```

| Property | PostgreSQL | Redis | MariaDB | OpenLDAP |
|---|---|---|---|---|
| Write endpoint | `postgres.svc-db-postgres.svc:5432` | `redis-central.svc-db-redis.svc:6379` | `mariadb.svc-db-mariadb.svc:3306` | `openldap.svc-db-openldap.svc:389` |
| Who picks the writer | CloudNativePG | Sentinel | Code of requirement 041 | Code of requirement 041 |
| A confirmed write is on | Two servers | One server | Two servers | One server |
| Requested memory per server | 3 GB | 128 MB | 2 GB | 1 GB |
| Start size of a volume | 20 GB | 2 GB | 20 GB | 2 GB |
| Backup | Every change after five minutes at most, base copy every day | None | Dump every night | Copy of the whole directory every night |

The requested memory is what the roles request on main today. The sizes, and the times of the backups, are start values that an inventory can change.

**On a customer's cluster** the same rules apply. The inventory names the storage class for local disks. An add-on that is already installed there is used if it has the same main and middle version as the role and meets decision 18, otherwise the deploy stops. More than three servers are fine, and each engine still has three instances. The customer removes a lost server, and the command of this requirement then only deletes the volumes of the engines on it. The tests of this requirement only cover k3s, so the times are no promise there.

**The S3 store** is named in the inventory, with its address and one pair of credentials per engine. Every installation with PostgreSQL needs it, and the inventory cannot switch the backup off. The address uses HTTPS. Every backup is encrypted with a key that stands in the inventory and that the store does not keep.

The store MUST keep deleted files for 30 days. The credentials in the cluster can delete a file, but not the kept version of it. Only the administrator of the store can bring it back. The deploy checks this: it writes a small file, deletes it, finds the kept version and fails to delete that one. It also fails to list the folders of the other engines. The 30 days themselves stay the word of the administrator, because not every store lets the cluster read its rules.

Backups in the store stay 30 days, and then the store keeps them for 30 days more. So data that an app deletes is gone from the store after about two months. The README of the role says this. It also says that a restore brings back data that was deleted since the backup, and that a sleeping `Cluster` still holds old data. When somebody else runs the store, that provider processes personal data for the operator of the installation, also when the backups are encrypted. The README then asks for a contract under Article 28 of the GDPR before the first backup. If the provider keeps the data outside the European Economic Area or can reach it from there, the README also asks for a legal basis of this transfer under Chapter V of the GDPR. In every case it asks the operator of the installation to name the purpose, the legal basis and the two months of the backups in the privacy notice.

The backups of MariaDB and OpenLDAP lie on the deploying host and on the host that fetches them, without encryption of their own, as [Backup and Restore on Kubernetes](../contributing/design/kubernetes-backup.md) describes. Both hosts keep them as long as every other backup there, and a run that fails sends the alarm of that role. No job looks for an overdue one yet, see the [open points](#open-points). The next paragraph does not concern them.

**A backup is overdue** when a change of PostgreSQL has waited longer than 15 minutes for the store, or when the newest base copy is older than 26 hours. A small job in the cluster checks this every 15 minutes. It sends its alarm by e-mail, and by Telegram if the inventory names a bot, as a failed backup does under Compose. The alarm names only the engine, the server and the time, so no personal data leaves the cluster with it. The network has to let both out. The same job deletes the folder of a replaced `Cluster` 30 days after the restore, because only a running `Cluster` cleans up its own.

## When a server dies

Nobody has to act when one server dies. The databases take writes again within the target times of this table. The time runs from the fault to the first confirmed write of a client that opens a new connection.

| What happens | PostgreSQL | The other three |
|---|---|---|
| The server of the writer is dead, hangs, or is cut off | 150 s | 90 s |
| The pod of the writer is gone | 30 s | 30 s |
| Planned change, per move of the writer | 10 s | 10 s |

All values are targets, calculated and not yet measured. They stay far below the five minutes, because the apps need time after the database.

PostgreSQL gets 150 seconds because CloudNativePG waits for Kubernetes to notice the silent server. In the worst case the dead server also led the control plane and the control plane store:

- up to 24 seconds until another server leads the control plane, and about 10 more for the control plane store,
- 50 seconds until the new leader calls the server silent, because it starts to count from zero,
- up to 20 seconds until a replica may take the Lease, because it has to see it unchanged for 15 seconds itself.

That makes up to about 105 seconds before PostgreSQL itself starts to switch. Then the other replica has to connect to the new writer before a write is confirmed. MariaDB and OpenLDAP do not wait for this, because their instances watch the Lease all the time.

**An open connection to a dead server** is closed on the side of the app, because the dead server cannot do it. Linux alone is too slow. It gives up 15 minutes after a request that nobody received, at the earliest. An app that already waits for an answer can wait for ever, unless it switched on the checks of Linux for silent connections. Shorter limits in the pod do not help such an app, and Kubernetes by default lets a pod set only some of them. If the programs on the server hang while its kernel still answers, no limit of Linux helps at all.

So each engine brings a small proxy that runs on every server, and an app reaches the write endpoint through the one on its own server. The proxy asks every instance whether it is the writer, because an open port does not prove it. When the writer moves, the proxy closes the old connections, and the app connects again. It sets no time limit for quiet connections, because some apps keep one open for hours. Requirement 041 closes old connections in the same way, but its proxy does not run on every server.

**A volume that only one server may use** stays tied to that server when it dies. This concerns the replicated volumes of apps, which belong to requirement 165. The volumes of the engines never move. With the 60 seconds of requirement 165 Kubernetes marks the pods of a dead server for deletion after 110 seconds at the earliest, but the dead server cannot confirm it. Six minutes later Kubernetes takes the volume away by force. The app would then be away for about eight minutes, which is too long.

A storage program can release the volume earlier by deleting such pods itself. In Longhorn, which the documentation of k3s describes, the setting is `node-down-pod-deletion-policy`, and by default it does nothing. Requirement 165 chooses the storage program. It also has to show that a server that is only cut off cannot go on writing to the volume.

**A server that never comes back** is removed with one command, `make k3s-forget-server host=<name>`. The command takes the server out of the cluster and deletes the volumes of all engines on it. It refuses while Kubernetes calls the server ready, while its SSH port answers, or while an engine on it has no other complete instance. Only the writer surely holds every confirmed write, so another server has to have the writer. An empty server then takes its place, and the instances copy their data to it. If a stranger may hold the old disk, personal data and passwords are on it. The README names the passwords to change.

## Part 1: PostgreSQL

**The cluster.** One CloudNativePG `Cluster` with three instances on three servers. A write is confirmed once one of the two replicas has it, and it waits when no replica is left. An app gives this protection up if it switches `synchronous_commit` off or cancels a write that waits. PostgreSQL then reports the write as stored, but here it does not count as confirmed. The instances use the image `ghcr.io/cloudnative-pg/postgis` for PostgreSQL 19, fixed by its full tag, which contains the time of the build. The role sets the character set and the sort order to the values that Compose uses, because they are fixed when the cluster is created. The role calculates the server settings with the same formulas as today, from the memory of the instance.

**How an app gets its database and its password.**

1. The inventory holds the password of the app, as today. User and database are named like the app, as today.
2. The password lands in the Secret of the app in the namespace of the app, as part of its normal environment.
3. The provider role puts user and password into a second Secret in `svc-db-postgres`. CloudNativePG only reads Secrets from the namespace of the cluster.
4. The provider role applies one `DatabaseRole` for the login and one `Database` with the extensions that the app declares. If somebody deletes one of these objects, the login, the database and its data stay.
5. The deploy waits until both objects report that their newest settings are applied. Then the app starts.
6. A new password gives both Secrets a new name. CloudNativePG sets the new password, the role closes the connections opened with the old one, and the pods of the app restart.

SQL that a role runs as administrator goes to the local socket inside the pod of the writer. No administrator password travels over the network.

**Backup and restore.** The Barman Cloud plugin copies every change to the S3 store after five minutes at most, and the whole cluster once a day. CloudNativePG restores into a new `Cluster` beside the old one, never into the old one. The new one needs its own subfolder in the store, otherwise it does not start to copy its changes there. The role brings one command for each of two cases:

- **Everything:** the command first puts the old `Cluster` to sleep, if there is one. Its pods stop, so no app writes any more, and its volumes stay. Then the command creates the new `Cluster` and prints its name. The administrator writes the name into the inventory. The next deploy moves the write endpoint there and sets the passwords of today again. The old `Cluster` sleeps until a person deletes it.
- **One app:** the command creates a new `Cluster` with one instance that only the command can reach. It stops the app, replaces its database in the running `Cluster` and starts the app. The new `Cluster` is removed in the end, also when the command fails. A wrong choice is undone with a second restore.

After the loss of all three servers there is no old `Cluster`. If a deploy finds none, but backups of one in the store, it installs the add-ons and stops before the engine. It names the restore command. After that command the next deploy goes on as above.

**When one server dies.** CloudNativePG promotes the replica that surely has every confirmed write. A writer stops itself within 15 seconds when it cannot renew its Lease and one of the two others does not answer either. Until then a writer that is cut off cannot confirm a write, because no replica answers it. After a move CloudNativePG allows no second one until a replica has caught up. When the server returns, its instance removes the writes that the new writer does not have, and then follows it. If that fails, it copies everything again.

**How it is tested.** As described under [Tests](#tests). The worst case gets its own run for each of the three faults of a server: the writer, the active operator, the active backup plugin, the leader of the control plane and the leader of the control plane store are all on that server. One more run lets one replica fall behind before the writer dies.

## Part 2: Redis

**The pilot comes first.** The operator is `redis-operator` of OT-CONTAINER-KIT, not a product of Redis Ltd. The Sentinels pick the new writer. The operator then moves the address, but only at its next check. It checks every 30 seconds, or every 5 seconds while it sees a running switch.

The operator knows two forms. If Redis and Sentinel are one Kubernetes object, the operator stops moving the address once Kubernetes reports the dead instance, after 40 to 55 seconds. A check that comes later is too late, and the address leads nowhere until the server returns. If Sentinel is an object of its own, the source of the operator does not have this stop. The pilot therefore starts with the second form.

The pilot passes when the criteria of part 2 hold with the operator and Redis runs in the release line of the role. One failed criterion that a setting cannot repair ends it. Then the Sentinel setup of requirement 041 MUST meet the same criteria. The result and the reason are written into this file.

**The result of the pilot, 2026-12-29.** The operator never started, because its images could not be loaded. `quay.io` is not among the hosts an agent of this repository may load from. The copy on `ghcr.io` answers, but its layers come from `pkg-containers.githubusercontent.com`, and the network of the test machine refuses that host. So nothing is proven for or against the operator itself: its form with two objects and the official image 8.12.2 stay untried. The second way is built: the project's own Sentinel setup in pods, with the official image, without a further image and without any right in the cluster.

**The cluster.** Three Redis instances and three Sentinels, one of each per server. Two Sentinels must agree after five seconds of silence. The writer refuses writes when no replica has answered for 3 seconds. The plan said 10 seconds. But Redis rounds this time up and looks once a second, and the new writer can open after about 7 seconds. With 10 seconds a writer that is cut off would have confirmed writes beside the new one, and more than 10 seconds of them could have been lost. The operator has its own Redis image, which ends at version 8.10.1. So the pilot would also have shown whether the official image in version 8.12.2 starts with it.

A program beside each instance, the keeper, decides after every start whether the instance may take writes. The Sentinels alone cannot do that: after a start of all pods at the same moment they would accept an empty instance as the writer. An instance opens when two Sentinels name it and its disk held the data, or when all others answer that they hold none. An instance that has just started, was cut off, or was the writer before says how old its data is, and only the one with the newest data may be picked. An empty instance is never picked. The Sentinels do not check this. In the first rounds they picked a former writer before it had copied from its successor, and the confirmed writes of 5.8 seconds were gone. After the loss of two servers they also picked the one that came back over the one that had kept running, because its link had been away for less time.

**How an app gets its database and its password.** Redis has no database per app. An app gets the address, the login and the password in its own Secret. It does not need to know Sentinel. A new password gives the Secrets a new name, then all pods that use it restart in the same deploy.

**Backup and restore.** None, as today. Redis holds caches and queues. Every instance still writes to its disk, so a restart of all three keeps the data. If all three disks are lost, Redis starts empty and the apps fill it again.

**When one server dies.** The Sentinels pick a replica, and the write endpoint follows. Up to 10 seconds of confirmed writes may be lost. If the old writer is cut off, these are the writes it still took after the fault.

**How it is tested.** As described under [Tests](#tests), with the project's own setup. Beside that a test starts three real Redis servers and Sentinels with the programs of the pods, and takes their data away in every combination.

## Part 3: MariaDB

**The cluster.** Three instances from the image of the role, one per server. Beside each database process runs the program of requirement 041 that picks the writer. If it stops, the instance stops too. A write is confirmed once one replica has received it, and it waits without limit when no replica answers.

**How an app gets its database and its password.** The provider role runs the same SQL as today inside the pod of the writer. It creates the database, the login and the rights, and the replicas copy them. The app gets the password in its own Secret. A new password runs the same SQL again, the role closes the connections opened with the old one, and the pods of the app restart with the new Secret. The administrator only logs in inside the pod, never over the network.

**Backup and restore.** It takes the way of [svc-bkp-kubernetes-2-local](../../roles/svc-bkp-kubernetes-2-local/), like the central PostgreSQL in that role. A timer on the deploying host runs every night. It writes one dump per app in the pod of the writer, together with the volumes of that app, and stores both on the disk of this host. The backup host fetches the finished copies from there. The copies have no encryption of their own, so the disks of both machines hold the data of the apps in plain form, readable by root only. No S3 store and no K8up take part, and the cluster knows nothing of the backup host. The deploy refuses the role while the copies stay on a server of the cluster and nobody fetches them.

The role brings the command for the restore. It restores one app into the running cluster, or all apps into an empty database cluster. The new database is filled beside the old one. Only after the program has reported that it is complete does a second call put it in the place of the old one, so a restore that breaks off before that leaves the old data as it was. The writes since the last dump are lost in a restore, one day of them at most. The inventory can run the timer more often.

**When one server dies.** The Lease of the dead writer ends after 15 seconds. The replica with the newest write takes it, applies everything it received and only then opens for writes. The Lease counts how often it was taken, and every write carries this number: a write of a later writer is newer than any write of an earlier one, and among writes of the same writer the higher number is newer. The new writer labels its pod, and the write endpoint follows the label. An instance that gives up the Lease goes the other way: it first closes for writes, then drops the label, then the Lease. The old writer comes back as a replica and drops writes that nobody confirmed. If its data still differs, it deletes its own copy and takes a fresh one from a healthy instance.

**How it is tested.** As described under [Tests](#tests). One more run lets both replicas fall behind before the writer dies.

## Part 4: OpenLDAP

**The cluster.** Three instances from the image of the role, one per server. Each copies from the two others, and only the holder of the Lease takes writes. The program that decides this on Swarm decides it here too, with a Lease as its lock. Every instance builds its settings from one rendered file, so a fresh one needs no deploy. Each instance calculates `memberOf` itself. No other add-on may write by itself, because only the writer changes entries.

**An empty instance never founds a directory.** The cluster knows its directory by a random name, and an instance that lacks it copies all entries before it opens a port. Only the first deploy, after all three instances said that they hold none, and a restore bring a directory in. When all three disks are lost, a deploy stops and asks for the restore.

**How an app gets its database and its password.** All apps use one directory. An app gets the address, the login and the password in its own Secret. A new password is set in the directory, and the pods that use it restart with the new Secret in the same deploy. Connections opened with the old password are closed.

**Backup and restore.** `svc-bkp-kubernetes-2-local` runs `slapcat` every night and keeps the output on the deploying host, from where a host outside fetches it ([why](../contributing/design/kubernetes-backup.md)). A restore loads it into one instance, beside the directory in use, and changes nothing else before that reported success. Then one setting gives the cluster the new directory, and the two others copy it. Everything written after the backup is lost.

**When one server dies.** Another instance takes the Lease after 15 seconds and opens for writes. The proxy asks every instance whether it is the writer, so no label is needed. The old writer closes for writes 10 seconds after its last contact with the Lease, without needing the network. Up to 10 seconds of confirmed writes may be lost, as with Redis. Logins fail until the switch is done, because they use the same address.

**How it is tested.** As described under [Tests](#tests). Afterwards all three instances are compared entry by entry.

## Tests

Each part has its own GitHub job. The job starts a cluster of three k3s servers in containers on one hosted machine, with that one engine and one real app. For a public repository this machine has 4 processors, 16 GB of memory and 14 GB of disk. The instances get less memory than in production, because three PostgreSQL instances alone would request 9 GB. The S3 store runs in a container beside the three servers. Each server also runs SSH, as a real one does. The job deploys with `MASK_CREDENTIALS_IN_LOGS: true`, the default of an installation, and receives the alarms itself. The job of MariaDB needs no store.

A job takes three hours at most. A part that does not fit into one job is split into several. The jobs run for every pull request that changes the engine, its add-ons or the shared base, and once a week on main.

Whoever builds a part picks the real app. It MUST NOT need an engine that is still missing. It runs on a server that survives, because moving apps belongs to requirement 165.

A test client writes one rising number every 200 milliseconds, each over a new connection, with the address and the password an app gets. After the fault it reads everything back and compares it with the numbers that were confirmed. Two more clients keep one connection open the whole time. They set no time limit of their own and switch the checks of Linux off. One sends its next request after the fault, and the other already waits for an answer when the fault happens. When a server is cut off, one more client writes from its side of the cut.

| Fault | What the test does |
|---|---|
| Pod gone | Deletes the pod of the writer without a grace period. |
| Server dead | Takes the network away from the server and then kills its container. A container that is only killed still closes its connections, and a dead server does not. |
| Server hangs | Freezes all processes of the server. |
| Server cut off | Takes the network away from the server. |
| Two servers gone | Kills two servers in the same way and later starts them again. |
| Planned change | Empties the server of the writer, changes a setting that needs a restart, and brings a new image. |
| Server lost for good | Kills a server, removes it with the command and adds an empty one under the same name. |

Below, "the server dies" stands for the three faults dead, hangs and cut off. A criterion holds only if it holds for all three.

## Acceptance Criteria

### Shared base, built with part 1

Part 1 fulfils these criteria for PostgreSQL. Every later part has a criterion of its own that repeats them for its engine. Target times stand under [When a server dies](#when-a-server-dies).

- [ ] A deploy that the cluster cannot serve stops before it changes anything lasting. The test covers two servers instead of three, a Kubernetes version the operator does not support, no storage class for local disks, a network that does not enforce its rules, an app whose engine does not run on Kubernetes, and a new release line of an engine that already holds data.
- [ ] A deploy of an engine with a backup in the S3 store stops in the same way if the store is missing, does not keep deleted files, lets the cluster delete a kept version, or lets one engine read the folder of another.
- [ ] In each case of the two criteria above the message names what is missing.
- [ ] A pod from a namespace that the service registry does not list as a consumer cannot open a connection to the engine, even with the same labels as a consumer.
- [ ] A consumer reaches the engine on the port of the write endpoint and on no other port.
- [ ] After a new password in the inventory and one deploy, the app works.
- [ ] After that deploy the old password is refused.
- [ ] After that deploy the connections opened with the old password are closed.
- [ ] SQL that a role runs as administrator reaches the writer, also after the writer has moved.
- [ ] The test takes an app out of the inventory, deletes its database objects in Kubernetes by hand and adds the app again. Its data is unchanged.
- [ ] A second deploy without a change restarts no pod of the engine and changes no object.
- [ ] The pod of the writer is gone, and the next write is confirmed within the target time.
- [ ] All pods of an engine are gone at once, and the next write is confirmed within 150 seconds for PostgreSQL and 90 seconds for the other three.
- [ ] One instance loses its disk, and the next write is confirmed within the same times.
- [ ] Both replicas lose their disks while an app writes, and the next write is confirmed within 300 seconds.
- [ ] During a planned change no gap between two confirmed writes is longer than the target time.
- [ ] In PostgreSQL and MariaDB no confirmed write is missing after the loss of a pod or after a planned change.
- [ ] The server of the writer dies, and a real app on another server works again within five minutes, without help. It stores and shows an item, or a user logs in.
- [ ] The server of the writer dies, and the two clients that keep their connection open both work again within five minutes, without help.
- [ ] The same run without the proxy fails for both clients, so the test really sees the fault.
- [ ] The server of the writer dies and comes back after ten minutes. Within five more minutes its instance follows the new writer, without help and without a second move of the writer.
- [ ] While one instance is missing, Kubernetes refuses to empty a second server.
- [ ] A server is lost for good and removed with the command. Within 15 minutes after an empty server in its place is ready, the engine has three equal instances again.
- [ ] The command for a lost server changes nothing in three cases: Kubernetes calls the server ready, its SSH port answers, or the engine has no other complete instance.
- [ ] The test deletes a backup with the credentials stored in the cluster. The administrator of the store brings it back, and a restore from it works.
- [ ] A deploy that brings a new image or a new operator takes a backup first.
- [ ] Such a deploy stops if that backup fails.
- [ ] Each of three broken backups raises the same alarm as a failed backup under Compose: one that fails, one whose program is killed halfway, and one that is overdue by a limit shortened for the test.
- [ ] A search for the passwords of the test finds none, plain or in Base64, in pod definitions, process lists, events, the logs of pods and deploy, and the files that the job uploads.
- [ ] All pods of the engines start in namespaces that enforce the level `restricted` of the Kubernetes pod security standards.
- [ ] No account that the deploy creates for an engine, its operator or its election can read a Secret in the namespace of an app.
- [ ] The test client reports a loss when the test deletes one confirmed write on purpose.

### Criteria of part 1: PostgreSQL

- [ ] A new app logs in with its own password and finds its own empty database.
- [ ] That database has the same character set and sort order as under Compose.
- [ ] The login of one app cannot connect to the database of another app.
- [ ] A database with each of the extensions `bloom`, `pg_trgm`, `pgcrypto`, `postgis`, `unaccent` and `vector` works after a deploy: one query per extension answers.
- [ ] The server of the writer dies, and the next write is confirmed within the target time.
- [ ] The server of the writer dies, and no confirmed write is missing.
- [ ] In the worst case described in part 1 the next write is confirmed within the target time.
- [ ] In that worst case no confirmed write is missing.
- [ ] When a replica has fallen behind, the next write is confirmed within the target time.
- [ ] When a replica has fallen behind, no confirmed write is missing.
- [ ] When the server of a replica dies instead, the next write is confirmed within the target time.
- [ ] When the server of a replica dies instead, no confirmed write is missing.
- [ ] With two servers gone no write is confirmed.
- [ ] Within five minutes after one of the two returns, writes go on.
- [ ] No confirmed write is missing afterwards.
- [ ] A client on the side of a writer that is cut off gets no write confirmed after the other side has a new writer.
- [ ] The test stops writing for one minute and later restores everything to a moment in this pause. Every write from before the pause is there and none from after it.
- [ ] After that restore the apps reach the database at the same address.
- [ ] All three servers and their disks are lost just before the next copy is due, and at most the confirmed writes of the last six minutes are missing after the restore.
- [ ] The database of one app is restored to a chosen minute, while another app sees no gap between two confirmed writes longer than one second.

### Criteria of part 2: Redis

- [ ] All criteria of the shared base hold for Redis, except those about backups and the store.
- [ ] Ten times in a row the server dies that has the writer and the active operator, and each time the next write is confirmed within the target time.
- [ ] A login without a password and one with a wrong password are refused.
- [ ] The server of the writer dies after a change of the password, and the next write is still confirmed within the target time.
- [ ] The server of the writer dies, and all missing confirmed writes fall into one span of 10 seconds at most.
- [ ] A writer that is cut off, or left alone by two lost servers, refuses writes after 10 seconds at most.
- [ ] All three instances are restarted at once, and a key that was written a minute earlier is still there.
- [ ] All data of Redis is lost, one deploy brings it back empty, and a consumer works again without a manual step.

### Criteria of part 3: MariaDB

- [ ] All criteria of the shared base hold for MariaDB, except those about the store and an overdue backup.
- [ ] A deploy with a central MariaDB and a backup stops before its first change when the copies would stay on a server of the cluster and nobody fetches them.
- [ ] A dump that fails and one whose program is killed halfway each fail the run by name. The incomplete dump is never restored.
- [ ] A restore that is killed before the new database is complete leaves the old one as it was, and a second run of the same command succeeds.
- [ ] A new app logs in with its own password and finds its own empty database.
- [ ] That database has the same character set and sort order as under Compose.
- [ ] The login of one app cannot read the database of another app.
- [ ] The server of the writer dies, and the next write is confirmed within the target time.
- [ ] The server of the writer dies, and no confirmed write is missing.
- [ ] The writer dies while both replicas still have received writes to apply, and no confirmed write is missing.
- [ ] With two servers gone no write is confirmed.
- [ ] Within five minutes after one of the two returns, writes go on.
- [ ] No confirmed write is missing afterwards.
- [ ] A writer that was cut off with writes nobody confirmed comes back as a replica with the same data as the new writer, without help.
- [ ] The dumps restore all apps into an empty database cluster, and every row from before the dump is there.
- [ ] The database of one app is restored from its dump, while another app sees no gap between two confirmed writes longer than one second.

### Criteria of part 4: OpenLDAP

- [ ] All criteria of the shared base hold for OpenLDAP.
- [ ] The server of the writer dies, and the next write is confirmed within the target time.
- [ ] The server of the writer dies, and all missing confirmed writes fall into one span of 10 seconds at most.
- [ ] A writer that is cut off, or left alone by two lost servers, refuses writes 10 seconds after its last contact with the Lease at the latest.
- [ ] On a customer's cluster whose control plane lives on, a writer that reaches no other instance refuses writes until a second one is back, although it still holds the Lease.
- [ ] Users still log in while that writer refuses writes.
- [ ] After the writer has moved under load, all three instances hold the same entries and the same `memberOf` values.
- [ ] A fresh instance gets no login request before it has the whole directory.
- [ ] After a restore into an empty database cluster users log in with their old passwords.
- [ ] After that restore they have the same groups.

## Not part of this requirement

- Moving the data of an existing installation from Compose or Swarm to Kubernetes.
- A new main version of PostgreSQL or MariaDB with existing data.
- Access to an engine from outside the cluster.
- Backups of the volumes of apps.
- Other engines, a second site, and addresses that only read.

## Open points

These points could not be checked in a document. A test or a pilot has to settle each one. The result goes into the README of the role, unless this file names another place.

1. **Open connections to a dead server.** No Kubernetes page describes what becomes of them. The proxy was chosen after a test on plain Linux on 2026-12-24, without Kubernetes. The first test of part 1 has to show that it works there for every consumer without a setting per app. It also has to show that the engine still lets only its listed consumers in, although it now sees the proxy, and that MariaDB does not block the address of a proxy after broken connections. The image of MariaDB 13.1 switches this block off with `host_cache_size=0` and `skip_name_resolve=1`, read from a running instance on 2026-12-30. While the proxy of a server restarts, the apps on that server have no database, so its update counts as a planned change. If the run without the proxy passes there, the proxy is not needed and goes, together with its criterion.
2. **All times in this file.** They are calculated from default values. The first green run of each part writes the measured values beside the targets.
3. **Extensions in the image.** The image documents `postgis` and `vector`. That it also brings `bloom`, `pg_trgm`, `pgcrypto` and `unaccent` is not stated there.
4. **Redis 8.12.2 with the operator.** No document and no test of the operator names this version. Still open, because the pilot could not load the operator. It matters only if the project goes back to the operator.
5. **The issues 1628 and 2013 of the MariaDB operator.** Their title and state were read on 2026-12-24 from a copy at issues.ecosyste.ms that may lag behind, so they have to be read again before part 3 starts.
6. **OpenLDAP and `olcReadOnly`.** Settled: an instance of 2.6.10 that is closed for writes refuses the apps and still copies from the others. The tests of the role with three real servers show it, and the [guide of the role](../../roles/svc-db-openldap/README.md#high-availability-on-kubernetes) builds on it.
7. **Dumps that are cut short.** The source of K8up suggests that the job fails but the incomplete dump stays in the store. The restore has to recognise it. No engine uses K8up now: the copy of MariaDB and the one of OpenLDAP end with a line that says that they are complete, and one without that line fails the run.
8. **Memory and disk of the GitHub machine.** Whether three servers and one engine fit was not measured.
9. **A server that was removed and starts again.** A control server that starts with its old disk does not join by itself: tested on 2026-12-30 with k3s 1.37.4 in containers, watched for two and a half minutes. A server that only runs apps was not checked. The [README of the servers](../../roles/svc-k3s-member/README.md#operations) says what to do.
10. **OpenLDAP on a customer's cluster.** There the control plane may live on when two servers are gone. Then the last instance keeps its Lease and would go on writing alone. It has to stop until a second instance is back (decided by the operator, 2027-01-01). That is not built yet, so the role refuses the cluster of a customer until then. A test has to show that logins go on meanwhile.
11. **An overdue backup of MariaDB or OpenLDAP.** A run that fails raises an alarm. A timer that never starts raises none, neither on the deploying host nor on the backup host.

## Risks

- **MariaDB 13.1 ends in the first quarter of 2027.** The role follows the short releases, so it has to move on before.
- **CloudNativePG 1.31 ends about June 2027** and supports Kubernetes 1.35 to 1.37. The versions of k3s and of the operator have to move together.
- **The Redis operator changed its switch logic on 7 December 2026**, so there is little experience with it. This matters only if the project goes back to the operator.
- **Local volumes have no enforced size.** The volume program of k3s ignores the limit, so one database can fill the disk of its server.
- **Whoever deletes the `Cluster` object deletes the volumes of PostgreSQL with it.** The way back is then the restore from the store.
- **A frozen server is not a dead server.** Its connections may stay open without an answer, so each engine is tested with it.

## Sources

All pages were read on 2026-12-24.

| Subject | Where it was read |
|---|---|
| CloudNativePG: supported versions of itself, Kubernetes and PostgreSQL | [supported releases](https://cloudnative-pg.io/documentation/current/supported_releases/) |
| CloudNativePG: a write waits for a replica | [CloudNativePG replication](https://cloudnative-pg.io/documentation/current/replication/) |
| CloudNativePG: Lease of the writer, time until it sees a silent server, which replica may take over | [failover](https://cloudnative-pg.io/documentation/current/failover/) |
| CloudNativePG: an isolated writer stops itself | [instance manager](https://cloudnative-pg.io/documentation/current/instance_manager/) |
| CloudNativePG: how a former writer comes back | [failure modes](https://cloudnative-pg.io/documentation/current/failure_modes/) |
| CloudNativePG: objects for databases and extensions | [databases](https://cloudnative-pg.io/documentation/current/declarative_database_management/) |
| CloudNativePG: objects for logins and their passwords | [roles](https://cloudnative-pg.io/documentation/current/declarative_role_management/) |
| CloudNativePG: own service names | [services](https://cloudnative-pg.io/documentation/current/service_management/) |
| CloudNativePG: character set and sort order of a new cluster | [bootstrap](https://cloudnative-pg.io/documentation/current/bootstrap/) |
| CloudNativePG: a restore always makes a new cluster | [recovery](https://cloudnative-pg.io/documentation/current/recovery/) |
| CloudNativePG: a cluster that sleeps keeps its volumes | [hibernation](https://cloudnative-pg.io/documentation/current/declarative_hibernation/) |
| CloudNativePG: changes reach the store after five minutes at most | [archiving](https://cloudnative-pg.io/documentation/current/wal_archiving/) |
| CloudNativePG: volumes belong to the `Cluster` object | [source, v1.31.0](https://github.com/cloudnative-pg/cloudnative-pg/blob/v1.31.0/internal/controller/cluster_restore.go) |
| Barman Cloud plugin: needs, and one namespace with the operator | [installation](https://cloudnative-pg.io/plugin-barman-cloud/docs/installation/) |
| Barman Cloud plugin: encryption with a key that the store does not keep | [object stores](https://cloudnative-pg.io/plugin-barman-cloud/docs/object_stores/) |
| PostgreSQL: a cancelled write may be on the writer only | [source, 19.0](https://github.com/postgres/postgres/blob/REL_19_0/src/backend/replication/syncrep.c) |
| Image for PostgreSQL 19 with PostGIS | [catalog](https://github.com/cloudnative-pg/postgis-containers/blob/main/image-catalogs/postgis-standard-trixie.yaml) |
| Content of the standard image, with pgvector | [PostgreSQL images](https://github.com/cloudnative-pg/postgres-containers/blob/main/README.md) |
| Redis operator: when it looks, and when a look ends without a move | [source, v0.28.1](https://github.com/OT-CONTAINER-KIT/redis-operator/blob/v0.28.1/internal/controller/redisreplication/redisreplication_controller.go) |
| Redis operator: supported Redis versions | [README](https://github.com/OT-CONTAINER-KIT/redis-operator/blob/v0.28.1/README.md) |
| Redis operator: Sentinel in the same object | [Redis operator replication](https://redis-operator.opstree.dev/docs/getting-started/replication/) |
| Redis operator: change of a password | [RedisReplication](https://redis-operator.opstree.dev/docs/configuration/redisreplication/) |
| Redis operator: change of the switch logic on 7 December 2026 | [release notes](https://github.com/OT-CONTAINER-KIT/redis-operator/releases/tag/v0.28.0), read as a copy at newreleases.io |
| Redis operator: newest own Redis image | [image tags](https://quay.io/repository/opstree/redis?tab=tags) |
| Redis: what Sentinel promises, refusing writes without a replica | [Sentinel](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/) |
| MariaDB 13.1: release and end | [release](https://mariadb.com/docs/release-notes/community-server/13.1/13.1.2), [end dates](https://mariadb.org/about/#maintenance-policy) |
| MariaDB: a write waits for a replica, a former writer drops unconfirmed writes | [semi-synchronous replication](https://mariadb.com/docs/server/ha-and-performance/standard-replication/semisynchronous-replication) |
| MariaDB: copy from a running instance | [mariadb-backup](https://mariadb.com/docs/server/server-usage/backup-and-restore/mariadb-backup/full-backup-and-restore-with-mariadb-backup) |
| MariaDB: dumps | [mariadb-dump](https://mariadb.com/docs/server/clients-and-utilities/backup-restore-and-import-clients/mariadb-dump) |
| MariaDB operator: issues 1628 and 2013 | [1628](https://github.com/mariadb-operator/mariadb-operator/issues/1628), [2013](https://github.com/mariadb-operator/mariadb-operator/issues/2013) |
| OpenLDAP: version in Debian 13 | [package](https://packages.debian.org/trixie/slapd) |
| OpenLDAP: copying between instances, one writer, clocks | [OpenLDAP replication](https://www.openldap.org/doc/admin26/replication.html) |
| OpenLDAP: `slapcat` on a running server | [maintenance](https://www.openldap.org/doc/admin26/maintenance.html) |
| OpenLDAP: `memberOf` per instance | [slapo-memberof](https://manpages.debian.org/trixie/slapd/slapo-memberof.5.en.html) |
| K8up: a command as the source of a backup | [application-aware backups](https://docs.k8up.io/k8up/2.16/how-tos/application-aware-backups.html) |
| K8up: a dump cannot be restored with its own object | [restore, v2.16.1](https://github.com/k8up-io/k8up/blob/v2.16.1/docs/modules/ROOT/pages/how-tos/restore.adoc) |
| Kubernetes: silent after 50 seconds | [node status](https://kubernetes.io/docs/reference/node/node-status/) |
| Kubernetes: a new leader counts anew | [source, v1.36.0](https://github.com/kubernetes/kubernetes/blob/v1.36.0/pkg/controller/nodelifecycle/node_lifecycle_controller.go) |
| Kubernetes: 15 and 2 seconds for a new leader | [controller manager](https://kubernetes.io/docs/reference/command-line-tools-reference/kube-controller-manager/) |
| Kubernetes: how a follower counts these seconds | [source, v0.36.0](https://github.com/kubernetes/client-go/blob/v0.36.0/tools/leaderelection/leaderelection.go) |
| Kubernetes: pods move after five more minutes | [taints](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/) |
| Kubernetes: level `restricted` | [pod security standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/#restricted) |
| Kubernetes: six minutes until it takes a volume away | [node shutdown](https://kubernetes.io/docs/concepts/cluster-administration/node-shutdown/#storage-force-detach-on-timeout) |
| Longhorn 1.13.1: volumes of a dead server | [node failure](https://longhorn.io/docs/1.13.1/high-availability/node-failure/), [settings](https://longhorn.io/docs/1.13.1/references/settings/) |
| Kubernetes: limits that a pod may set itself | [sysctls](https://kubernetes.io/docs/tasks/administer-cluster/sysctl-cluster/) |
| Linux: how long a dead connection stays open | [IP settings](https://docs.kernel.org/networking/ip-sysctl.html) |
| k3s: storage class for local disks | [storage](https://docs.k3s.io/add-ons/storage) |
| k3s: the volume program ignores the size | [local-path-provisioner](https://github.com/rancher/local-path-provisioner/blob/master/README.md) |
| GitHub: size of a hosted machine | [hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) |
