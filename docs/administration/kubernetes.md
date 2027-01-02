# Deploy to a customer's cluster ☸️

Use this guide when the apps should run on a Kubernetes cluster that already exists. It is for the administrator of that cluster. You know Kubernetes, but you do not need to know Infinito.Nexus.

One host outside the cluster does the deploy, called the deploying host below.
It talks only to the API of the cluster, and nobody needs access to your servers.
Use a host of its own for it. The deploy upgrades the packages of that host. It installs Docker there to build images, wrapper scripts, timers of systemd and a `kubectl` that uses the deploy account.
It stops when `/usr/local/bin/kubectl` already belongs to somebody else, so work on the cluster from another host.

These things stay in the cluster:

- the apps, each in a namespace of its own
- the namespace `infinito-check`, where the deploy tries the cluster with small pods and deletes them again
- the namespace `infinito-deploy` with the deploy account, and the rights of that account

## Which apps run on Kubernetes 📦

The switch `modes.kubernetes.enabled` in the `meta/services.yml` of an app shows whether it runs there. Do not set it yourself: an app that is not ready fails or loses data.
Every app without it still needs Compose or Swarm, and the deploy refuses an inventory that sends one of them to a cluster.
A role with `own_cluster: true` beside the switch runs only on the cluster that Infinito.Nexus sets up itself. On your cluster the deploy refuses it, as it does the central [PostgreSQL](../../roles/svc-db-postgres/), [MariaDB](../../roles/svc-db-mariadb/), [Redis](../../roles/svc-db-redis/) and [OpenLDAP](../../roles/svc-db-openldap/).

## Backups 💾

The role [svc-bkp-kubernetes-2-local](../../roles/svc-bkp-kubernetes-2-local/) saves every volume and every PostgreSQL and MariaDB database of your apps each night to the disk of the deploying host.
On a cluster that Infinito.Nexus set up itself, this includes each database in the central PostgreSQL and the central MariaDB, and the whole directory of the central OpenLDAP with its users, passwords and groups. What this guide says about these central engines counts only there.
It starts at 01:52, after the backup of the secrets of that host.
The copy to a USB device starts at 02:00 and does not wait for it, so that device can lack the backup of the last night.
It waits for programs like these when they run already, and so does the backup of the secrets: whoever waits longer than an hour fails.
Without this role nothing of your apps is saved.
The role is new and has run on test clusters only, so try a [restore](#restore-) once before you rely on it.

1. Add `svc-bkp-kubernetes-2-local` to `--include` when you [fill the inventory](#fill-the-inventory-), for the same host as `svc-k8s-api`. Do so together with the first app that keeps data: a backup that saves nothing fails, and so does the deploy that starts it.
   Add [svc-bkp-secrets-2-local](../../roles/svc-bkp-secrets-2-local/) for the same host too. It saves the secrets that the deploy made itself. They lie in `/var/lib/infinito/secrets` on that host alone, neither in the inventory nor in the backup of the apps.
2. Give that host enough disk. It needs room for all data of the apps, because each night copies everything before it stores an unchanged file only once. The backup always leaves 15 percent of the disk free. A volume that does not fit beside them is not saved, and the backup fails.
3. Fetch the backups to another host with [svc-bkp-remote-2-local](../../roles/svc-bkp-remote-2-local/). It asks the deploying host by itself when both are in one inventory. Otherwise a deploying host that breaks takes the backups with it.
4. Renew the token of the [account](#create-the-account-) by hand before its 30 days are over, and deploy, because the backup uses the one of your last deploy. When it ends in less than about four and a half hours, the backup fails with a message that names the end, and no app is stopped for it.
5. Watch the alarm. A backup that misses a volume, saves nothing or finds no room fails, and the host sends the same message as for every other failed service.
6. Give the disk more room when backups fail for lack of it and the log of the clean-up says that a backup `is still needed and keeps the disk above the limit`. That is the newest complete one, and it stays until a newer one is complete. When it takes the room that a large volume needs, no newer one ever is. If you cannot give more room, copy the named folder to another host, check the copy, and only then delete the folder.

Once a backup exists, each deploy makes a new one before it changes an app, and it ends when that backup fails. Add `--skip-backup` to a deploy that repairs the cause.

You should know eleven things about it:

- **An app is away while its volumes are read.** It stops, its volumes are copied, and it starts again. An app with a database keeps the database running.
- **Some apps go on running while they are copied.** Their role says so with `backup.stop_required: false` in `meta/services.yml`, for example [Jellyfin](../../roles/web-app-jellyfin/) and [Home Assistant](../../roles/web-app-homeassistant/). A file that such an app writes at that moment can be broken in the copy, above all the file of an SQLite database, and the backup still counts as complete. Try a [restore](#restore-) of such an app before you rely on its backup.
- **A deploying host that dies meanwhile leaves that app stopped.** The next backup starts it again. To start it earlier, run this as root on that host:

  ```bash
  cd /opt/scripts/systemctl/svc-bkp-kubernetes-2-local
  python3 script.py settings.json --resume
  ```

- **Backups are not encrypted.** Only root can read them on the deploying host, and the account that fetches them can read them too.
- **Passwords are not in the backup.** Keep the inventory folder and its file `.password` in a second place. Without them a restored app cannot be deployed.
- **A central engine is saved by its databases.** Each one lies in the backup of its app as `postgres_<database>` or `mariadb_<database>`, and one that belongs to no app lies below `svc-db-postgres` or `svc-db-mariadb`. A database without a complete dump fails the backup by name. When the database of a deployed app is gone, every backup fails and names it until the app has it again, also the first backup on a new host. The volumes of the instances, `postgres-1` to `postgres-3` and `data-mariadb-0` to `data-mariadb-2`, are listed below `left_out`, and that is right.
- **The central OpenLDAP is saved as one directory.** It lies below `svc-db-openldap` as `openldap_directory`. Its volumes `data-openldap-0`, `data-openldap-1` and `data-openldap-2` are listed below `left_out`, and that is right.
- **What a role leaves out is named.** The journal and the file `manifest.json` of each backup list the volumes that are left out and those that failed.
- **`LATE` with the name of an app means that its data is saved.** The backup is complete, but the app did not start again in time, so look at the app.
- **An app that left the inventory is not saved any more.** While it still runs in the cluster, one backup fails and names it. The backups after it only list it below `left_out`. Add it to the inventory again, or [delete its namespace](#remove-an-app-).
- **A volume that the cluster lost fails one backup.** The backups after it count as complete and only list the volume below `left_out`. From then on the clean-up may delete the older backup that still holds it. [Restore](#restore-) the volume before that, or copy the folder of that backup to another host.
- **A volume that no service mounts is read as the user `nobody`.** An older release of an app can leave one behind. When its files are closed to other users, every backup fails and names it. The deploy account cannot delete a volume. Look at what it holds, then delete it yourself:

  ```bash
  kubectl delete persistentvolumeclaim --namespace web-app-example --field-selector metadata.name=<volume> --selector '!cnpg.io/cluster,!infinito.nexus/engine'
  ```

  **Never delete a volume in the namespaces `svc-db-postgres` and `svc-db-mariadb`.** Each one is an instance of a central engine with the databases of all apps. No service of an app mounts it, so it only looks unused. The command above does not find them. The backup leaves these volumes out and never asks you to delete one. The one exception is the instance of a server that never comes back, see [svc-db-postgres](../../roles/svc-db-postgres/README.md#high-availability-on-kubernetes) and [svc-db-mariadb](../../roles/svc-db-mariadb/README.md#high-availability-on-kubernetes).

  If the app still lists the volume in its `meta/volumes.yml`, you can keep it instead and leave it out of the backup with `backup: false` there.

The deploy refuses an inventory that names `svc-bkp-volume-2-local`, because that app saves the volumes of Docker only.

## What the cluster must provide 📋

The deploy checks this list before it changes anything in the cluster. First it reads the inventory, then it asks the cluster. Each of the two messages names everything that is missing, as far as it can be seen in one run.

| Topic | What is needed |
|---|---|
| Version | Kubernetes 1.35 or newer |
| Storage | A StorageClass for the volumes of the apps, either the default class or one you name |
| Network policies | A network plugin that enforces `NetworkPolicy`. The check tries it with two small pods |
| Names | Pods find each other by name. [Names in your cluster](#names-in-your-cluster-) says which clusters need a setting for it |
| Way in | A Service of type `LoadBalancer` gets an address |
| Public images | Every server can pull from the registries the apps name, such as Docker Hub. The check pulls `busybox` from there |
| Own registry | A container registry that the deploying host can push to and every server can pull from. Only needed for apps that build their own image |
| Sandbox | A RuntimeClass `runsc` that starts a pod in [gVisor](https://gvisor.dev/docs/user_guide/containerd/quick_start/). Only needed for apps that run the code of an AI model. The deploy never starts one of them without it |
| Pod Security | The admission of Pod Security is on, and each namespace of an app has the level `restricted`, so no app runs as root |
| Rights | The deploy account and the namespaces from this guide |

The deploying host itself loads its packages, public images and the program `kubectl` from `dl.k8s.io`.

The API does not show four things, so please check them yourself:

- **Encryption between servers:** Your network plugin MUST encrypt what pods on different servers send each other, for example with WireGuard. The apps talk to each other over plain HTTP, and passwords travel that way too. The deploy stops until you confirm it with `NETWORK_KUBERNETES_ENCRYPTED`.
- **Processes per pod:** Apps need up to 4096 processes in one pod. Compare this with `podPidsLimit` in the configuration of your kubelets.
- **Volumes of a lost server:** Your storage MUST release the volumes of a dead server by itself. Otherwise an app cannot start again on another server.
- **Age of logs:** The logs of web servers hold the addresses of visitors. Kubernetes limits their size and not their age, so your cluster decides how long they stay.

## Create the account 🔑

The account gets rights in two kinds of namespaces: those of its apps, and `infinito-check`.
There it creates and deletes objects, reads and writes Secrets, runs commands in a pod and reads its log.
In the whole cluster it may only read the storage classes and the runtime classes.
It cannot create or change a namespace, read the Secrets of your system, or reach a server.

1. Create the account and its rights. Read [rights.yaml](../../roles/svc-k8s-api/files/rights.yaml) before you apply it. Apply it again after each update of Infinito.Nexus, because a new release can need another right:

   ```bash
   kubectl apply -f rights.yaml
   ```

2. Create a token that lives 30 days. The nightly [backup](#backups-) uses it too. Nothing renews it for you: before the 30 days are over, create a new one, store it in the inventory again and deploy. Your cluster may shorten its lifetime, then renew it sooner:

   ```bash
   kubectl create token infinito-deploy --namespace infinito-deploy --duration 720h
   ```

3. Print the certificate authority of your cluster in base64:

   ```bash
   kubectl config view --raw --minify --flatten \
     --output 'jsonpath={.clusters[0].cluster.certificate-authority-data}'
   ```

4. Write an access file `access.yaml` that only you can read. It holds one cluster and one user:

   ```yaml
   apiVersion: v1
   kind: Config
   clusters:
     - name: customer
       cluster:
         server: https://api.cluster.example:6443
         certificate-authority-data: <certificate authority in base64>
   users:
     - name: infinito-deploy
       user:
         token: <the token>
   contexts:
     - name: customer
       context:
         cluster: customer
         user: infinito-deploy
   current-context: customer
   ```

## Fill the inventory 📝

The inventory is a folder that says which app runs where. The [Deploy Guide](deploy.md) describes it. Run the commands below where Infinito.Nexus is installed.

1. Create the inventory for the deploying host with the group `svc-k8s-api` and the group of each app. The groups `svc-k3s-member` and `svc-swarm-node` MUST stay empty:

   ```bash
   infinito administration inventory provision /etc/infinito.nexus/inventories/customer \
     --inventory-file /etc/infinito.nexus/inventories/customer/devices.yml \
     --host deploy.example \
     --vars-file inventories/<env>/default.yml \
     --include 'svc-k8s-api,svc-ai-tika'
   ```

   It also creates the file `.password`, which protects the secrets, and `host_vars/deploy.example.yml` with the variables of the host.

2. Change into that folder and encrypt the access file. The command reads it from its input, so the token appears in no process list:

   ```bash
   ansible-vault encrypt_string --vault-password-file .password --stdin-name access_file < access.yaml
   ```

3. Open `host_vars/deploy.example.yml`. It already has the key `applications`, and below it an empty `access_file`. Put the result in the place of the empty value, and keep everything else below `applications`:

   ```yaml
   applications:
     svc-k8s-api:
       secrets:
         credentials:
           access_file: !vault |
             ...
   ```

   Do the same with `registry_push` and `registry_pull` when your registry asks for a password. Each takes the content of a Docker `config.json`. The second one needs to read only. An app gets only the entry that opens its own images, and a file without such an entry is refused by name.

4. Add the settings of your cluster to the same file, each at the start of a line:

   ```yaml
   KUBERNETES_REGISTRY: registry.example/infinito
   KUBERNETES_STORAGE_CLASSES:
     replicated: fast
   NETWORK_KUBERNETES_POD_CIDR: 10.42.0.0/16
   NETWORK_KUBERNETES_SERVICE_CIDR: 10.43.0.0/16
   NETWORK_KUBERNETES_CLOSED_CIDRS:
     - 10.42.0.0/16
     - 10.43.0.0/16
     - 192.0.2.0/24
   ```

   - **`KUBERNETES_REGISTRY`:** The registry of the images an app builds itself. Leave it out when no app builds one.
   - **`KUBERNETES_STORAGE_CLASSES`:** The storage class of the volumes. Keep the word `replicated`, it stands for the volumes of all apps. Without this variable the volumes take the class that is the default one at the time of the first deploy.
   - **`NETWORK_KUBERNETES_POD_CIDR`:** The range of your pods.
   - **`NETWORK_KUBERNETES_SERVICE_CIDR`:** The range of your Services.
   - **`NETWORK_KUBERNETES_CLOSED_CIDRS`:** The ranges of your pods, Services and servers. No app reaches them as part of the internet. The deploy stops when the list leaves out the pods, the Services or a server that ran a pod of the check.
   - **`NETWORK_KUBERNETES_ENCRYPTED`:** Your word that the cluster encrypts the traffic between its servers. The example leaves it out on purpose: add it with the value `true` only after you checked the network plugin, because the deploy cannot see it. A cluster with a single server sends nothing between servers, so `true` is right there too.

### Names in your cluster 📛

Every app asks the name service of the cluster, and its network policies allow nothing else for names.
The deploy expects what most clusters have:

- The name service answers on the tenth address of the range of the Services.
- Its pods run in `kube-system` with the label `k8s-app: kube-dns` and listen on port 53.
- Every name ends in `cluster.local`.

A cluster that differs needs the matching variable beside those above.
The check looks up a name in the same way as an app does, and says which variable to look at.
This example shows the names of a cluster with OpenShift:

```yaml
NETWORK_KUBERNETES_DNS_RESOLVER: 172.30.0.10
NETWORK_KUBERNETES_DOMAIN: cluster.local
NETWORK_KUBERNETES_DNS_RULE:
  to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: openshift-dns
      podSelector:
        matchLabels:
          dns.operator.openshift.io/daemonset-dns: default
  ports:
    - port: 5353
      protocol: UDP
    - port: 5353
      protocol: TCP
```

`NETWORK_KUBERNETES_DNS_RULE` is one egress rule of a `NetworkPolicy`, with the port of the pod and not the one of the Service.
Name the namespace with `kubernetes.io/metadata.name` below `matchLabels`, as above, because the network check of the MCP tests reads it there.
A name service that answers on an address of the server itself, such as NodeLocal DNSCache, takes an `ipBlock` with that address below `to`.

No deploy to OpenShift has been tried yet, and the names alone are not enough there. Its default rule `restricted-v2` [refuses the fixed user numbers](https://access.redhat.com/solutions/7069472) that every app has. The service accounts in the namespaces of the apps and in `infinito-check` need a rule that allows them, such as `nonroot-v2`.

## Deploy 🚀

1. Run the deploy as the [Deploy Guide](deploy.md) shows. This first run stops: it names the namespaces that are missing, and nothing was deployed. It also wrote them to `/etc/infinito/kubernetes/namespaces.yaml` on the deploying host.

2. Copy that file to where you administer the cluster. Only root can read its folder on the deploying host. Read the file, then create the namespaces:

   ```bash
   kubectl apply -f namespaces.yaml
   ```

3. Run the deploy again. When the cluster lacks something, the message lists it and nothing was deployed.

Repeat the three steps when an app is added.

A deploy that names single apps with `--id` MUST also name `svc-k8s-api`. Otherwise it stops before it changes the app, because nothing checked the cluster and the token could be an old one. The backup learns of a new app by itself.

## Restore ⏪

A restore replaces the volumes and databases of an app with those of one backup. Everything the app wrote after that backup is lost.
An app with a database in the central PostgreSQL or MariaDB gets only this database back. The databases of the other apps stay as they are, and those apps go on running.
The directory of the central OpenLDAP belongs to all apps, so it comes back only as a whole, and only when you name `svc-db-openldap` or restore every app.
Run the commands as root on the deploying host.

### One app or all apps, the cluster still runs 🔁

1. List the backups. The name of a folder is the time it started, in UTC:

   ```bash
   ls -d /var/lib/infinito/backup/*/backup-kubernetes-to-local/*
   ```

   The restore refuses a backup that another host made, or one in a folder you moved aside. When you know where it comes from, copy it to `/root/restore` with `cp -a` and use the copy.

2. Read what the backup holds. An app that is listed below `failed` is not complete in it, and the restore refuses it. Choose an older backup for this app:

   ```bash
   less <backup>/manifest.json
   ```

3. Restore. Name the apps, or name none to restore every app of the backup:

   ```bash
   cd /opt/scripts/systemctl/svc-bkp-kubernetes-2-local
   python3 roles/svc-bkp-kubernetes-2-local/files/python/recover.py settings.json <backup> web-app-example
   ```

   The command first saves the state of now as a new backup. Then it checks that the old backup is still whole, stops the app, puts the data back and starts the app again. It ends with `OK`.
   When no backup holds all of the app, `--incomplete` brings back what is there and names what stays as it is.
   The clean-up of old backups does not touch this backup until the command ends.

4. Open the app and look for something you know was there.

When the command ends with `ERROR`, read the message above it:

- **The backup before the restore failed:** Nothing was replaced. This happens when a volume cannot be read any more. When the state of now is worth nothing, add `--no-safety-backup`. It also happens when an app does not start any more. The journal then calls the backup complete, and you lose nothing with `--no-safety-backup`.
- **The backup `does not hold` a volume:** The backup of this volume failed, or the cluster had lost the volume before the backup was made. With `postgres_...` or `mariadb_...` in the name it is a database, which the backup can also be too old for. No app was touched. Take another backup that holds the volume. When none does, run the command again with `--incomplete`: the volume stays as it is, and the rest comes back.
- **An app `has no volume`, and none of its services mounts it:** The backup holds a volume that the cluster does not have any more, for example because a newer release of the app dropped it. The app was not touched. If the last deploy of this app broke off, finish it first. Then run the command again with `--incomplete`: it names the volume, leaves it in the backup and brings back the rest. When the message says `deploy it` instead, the app needs the volume, so deploy the app first.
- **`has no volume postgres_...` or `mariadb_...`:** The central engine has no database for this app. Deploy the app first, because the deploy makes the database and its login.
- **Volumes that `are instances of an engine`:** The backup is older than the backup of single databases, and holds the files of the central PostgreSQL. They never replace a running instance. Name the apps to restore, and take a newer backup for their databases.
- **`run with another login than the one of the app`:** An administrator made a view, a routine, a trigger or an event in the database of an app. The backup of this app fails, because no restore could bring it back: SQL from a backup only has the rights of the app. Remove it, or make it again with the login of the app.
- **`does not belong to exactly one login`:** Two logins of the central MariaDB have rights to the database, or none has. The old database stays. Take the rights from the login that is not the one of the app, or deploy the app, then run the command again.
- **`an administrator owns the database`:** Somebody made this database by hand with the login of the administrator. SQL from a backup never runs with such a login. No app was stopped. Give the database an owner of its own, then run the command again.
- **`FAILED` with the name of an app:** Once the restore has begun to change this app, it stays stopped, so that nobody works with half of its data. Remove the cause and run the command again with `--no-safety-backup`, because the first run saved the state from before. Until then each backup fails, and a deploy refuses this app. Deploy other apps with `--skip-backup`. The clean-up spares this backup only while the command runs, so stop the timers as in step 1 of [the cluster is lost](#the-cluster-is-lost-) until it ends with `OK`, and again after each deploy. The next deploy after that starts them.

When the restore broke off without `OK` and without `ERROR`, for example because the host restarted or your connection to it ended:

1. The app it worked on stays stopped. The apps after it were not touched. Nothing changes in the cluster later: a PostgreSQL database is filled beside the old one, and only a second, short call replaces the old one. The restore sends this call after the new database is complete. So the old database is there until the restore got to this call. The second call for a database in the central MariaDB moves all tables in one step and then brings the views, routines and triggers. When the tables cannot move, for example because a session holds them for more than 30 seconds, the old ones stay and get their triggers and views back. When it broke off after the move, the database lacks a part of the new ones, and its old tables wait in a database `infinito_replaced_...` until the next restore of this app removes it. The second call ends on its own when the connection to it is lost. A MariaDB that an app brings itself is replaced during its second call, and is incomplete when that call broke off.
2. Run the same command again with `--no-safety-backup`, because the first run saved the state from before. It replaces everything of the app once more and starts it.
3. To go back to the state from before the restore instead, restore the backup that the first run made. It is the newest one in the list of step 1 above.

A restore of the central OpenLDAP that broke off leaves one of two states:

- **The users still see the directory from before the restore.** The new one was loaded beside it, or only a part of it. Nothing changes later by itself. Run the same command again with `--no-safety-backup`: it removes what the first run left and loads the backup once more. If you do not want the restore any more, there is nothing to do.
- **The instances already restart one after the other.** The new directory is in use, and Kubernetes finishes the change without the program. Wait until all three are ready:

  ```bash
  kubectl rollout status statefulset/openldap --namespace svc-db-openldap
  ```

To give up the restore and start the app with the data that is there, remove the mark and deploy the app with `--skip-backup`:

```bash
kubectl annotate deployments --all --namespace web-app-example infinito.nexus/stopped-by-restore-
```

### Only the deploying host is lost, the cluster still runs 🔌

Restore no app. Its data is in the cluster and newer than every backup. The apps go on running, but until the new host is ready nothing saves them.

1. Set up a new deploying host with the inventory folder and its `.password` from their second place. When the token of the [account](#create-the-account-) has ended meanwhile, create a new one and put it into the inventory.

2. Bring back what earlier deploys made on the lost host, before the first deploy from the new one: their secrets, the certificate authority and the certificates. Both hosts need `rsync`. Run this as root on the host that fetches the backups, with the newest `<time>`:

   ```bash
   rsync -aHAX --numeric-ids /var/lib/infinito/backup/<id>/backup-secrets-to-local/<time> root@deploy.example:/root/restore/
   ```

   Then run this as root on the new host, with Infinito.Nexus installed there. `localhost` is the new host itself:

   ```bash
   infinito administration recover secrets /root/restore/<time>/files localhost --no-safety-backup
   ```

   Without this step the apps run on, but the recovery key of OpenBao is gone, and nobody can make it again. A certificate authority that Infinito.Nexus made itself is gone too: the deploy makes a new one, and no device trusts it.

3. [Deploy](#deploy-) as usual, then delete `/root/restore`, because it holds passwords that are not encrypted. The new host has no backup yet, so this deploy makes the first one at its end.

The older backups stay on the host that fetches them, below the `<id>` of the lost host. To restore an app from one of them, copy it to `/root/restore` of the new host, as step 4 of the section "The deploying host is lost too" below does.

### The cluster is lost 🆘

1. Stop the timers of the backup and of the clean-up on the deploying host. A backup of the new cluster would hold empty apps, and the clean-up would then delete older backups for it. The last two timers start the clean-up as well when the disk is full:

   ```bash
   systemctl stop 'svc-bkp-kubernetes-2-local.*.timer' 'cln-bkps.*.timer' 'cln-disc-space.*.timer' 'hlth-disc-space.*.timer'
   ```

   Then copy the secrets that earlier deploys made, once and before step 3. That deploy starts every app anew, and the new recovery key of OpenBao replaces the one that fits your backup:

   ```bash
   cp -a /var/lib/infinito/secrets /root/secrets-before
   ```

2. Prepare a new cluster as this guide describes, with the same inventory: the account, the access file and the namespaces.

3. Deploy without a backup, because the new cluster is still empty and a backup of it would fail:

   ```bash
   infinito administration deploy dedicated /etc/infinito.nexus/inventories/customer/devices.yml \
     --password-file /etc/infinito.nexus/inventories/customer/.password \
     --skip-backup
   ```

   Every app now runs without data. Do not let anybody use it yet.
   A deploy starts every timer again when it ends, so repeat the command of step 1 now. Do the same after a restart of the host.

   When the volumes of all three OpenLDAP instances are lost but the cluster still runs, the deploy stops and says that no instance holds the directory. That is right: an empty directory would lock out every user. Do step 4 with `svc-db-openldap` as the only app, and deploy again.

4. Restore every app from the newest complete backup from before the loss. A backup that ran after the new deploy holds empty apps:

   ```bash
   cd /opt/scripts/systemctl/svc-bkp-kubernetes-2-local
   python3 roles/svc-bkp-kubernetes-2-local/files/python/recover.py settings.json <backup> --no-safety-backup
   ```

   An app that is in the backup but not in the inventory stops the command before it changes anything. Add the app, or name the apps to restore.
   `FAILED svc-db-postgres` or `FAILED svc-db-mariadb` means that the backup also holds the database of an app that had left the inventory. The other apps are restored. To get this one back, add its app, deploy it and restore it by name.

   When this restored `web-app-openbao`, put the secrets back that belong to its data. Leave this out when OpenBao was not restored: the recovery key of step 3 is the one that fits then.

   ```bash
   cp -a /root/secrets-before/. /var/lib/infinito/secrets/
   ```

5. Open the apps and look for something you know was there.

6. Deploy once more, now without `--skip-backup`. This saves the restored apps and starts the timers again. Then delete `/root/secrets-before`.

The central MariaDB can lose all three volumes while the cluster lives on. Its instances then start with an empty database by themselves, and the apps that use it stop working. Leave out step 2, and name these apps at the end of the command in step 4, so that the others keep what they have.

### The deploying host is lost too 🖥️

1. Do steps 1 and 2 of [only the deploying host is lost](#only-the-deploying-host-is-lost-the-cluster-still-runs-), without its deploy.

2. Copy the secrets, for the reason that step 1 of [the cluster is lost](#the-cluster-is-lost-) names:

   ```bash
   cp -a /var/lib/infinito/secrets /root/secrets-before
   ```

3. Do steps 2 and 3 of that section.

4. Bring one backup of the apps from before the loss back. It has a `<time>` of its own. Run this as root on the host that fetches the backups:

   ```bash
   rsync -aHAX --numeric-ids /var/lib/infinito/backup/<id>/backup-kubernetes-to-local/<time> root@deploy.example:/root/restore/
   ```

5. Do steps 4 to 6 of that section with `/root/restore/<time>` as the backup, then delete `/root/restore`. The restore refuses a place where another account could put something else instead of the backup, and one that a link leads to. It accepts a folder like `/tmp` above the backup, because others may write there, but not rename or replace what is not theirs.

## Remove an app 🧺

The deploy account cannot delete a namespace. After you take an app out of the inventory, delete its namespace yourself. This deletes the data of the app.
Do it before the next deploy: a deploy starts with a backup, and that backup fails once for an app that still runs and is not in the inventory any more.
The first command lists every namespace of Infinito.Nexus:

```bash
kubectl get namespaces --selector app.kubernetes.io/managed-by=infinito
kubectl delete namespace svc-ai-tika
```

## Remove everything 🧹

This deletes the apps and their data. Make a [backup](#backups-) first and bring it to another host, and look at the list before you delete:

```bash
kubectl get namespaces --selector app.kubernetes.io/managed-by=infinito
kubectl delete namespaces --selector app.kubernetes.io/managed-by=infinito
kubectl delete -f rights.yaml
```

Then remove what lies outside the cluster:

- volumes that your StorageClass keeps after a claim is deleted (`reclaimPolicy: Retain`)
- the images in the registry
- on the deploying host, the directory `/etc/infinito/kubernetes` with the access file and the list of namespaces
- on the deploying host, the link `/usr/local/bin/kubectl` and the directory `/usr/local/lib/infinito/kubernetes` with the program
- on the deploying host, the directory `/opt/compose` with the rendered files of each app and its passwords
- on the deploying host, Docker with the images it built, the wrapper scripts in `/usr/bin`, such as `container` and `compose`, and the timers of systemd. Giving up the whole host is simpler

An issued token ends with its account.
