# OpenLDAP

## Description

Unleash the potential of centralized identity management with [OpenLDAP](https://www.openldap.org/). This powerful directory service provides a robust platform for managing users, groups, and organizational units while ensuring secure, scalable, and efficient authentication and authorization.

## Overview

Deploy OpenLDAP in a Docker environment with support for TLS-secured communication via an NGINX stream proxy. OpenLDAP offers advanced directory management capabilities, including flexible schema definitions, dynamic configuration overlays, and comprehensive query support with LDAP search utilities.

## Features

- **Centralized Identity Management:** Maintain a unified repository for all users and groups with robust organizational structures.
- **Flexible Schema Support:** Customize and extend directory schemas to meet diverse organizational requirements.
- **Secure Communications:** Enable TLS encryption for data in transit when accessed through an NGINX reverse proxy.
- **Dynamic Configuration:** Leverage runtime configuration overlays to adjust directory settings without downtime.
- **Comprehensive Query Capabilities:** Utilize LDAP search tools to efficiently query and manage directory data.
- **High Performance and Scalability:** Designed to handle large-scale deployments with rapid lookup and authentication response times.
- **Profile Attributes:** The auxiliary class `infinitoUser` allows the country, phonetic name and time zone attributes that `inetOrgPerson` lacks, so Keycloak can write the full profile back to the directory.
- **Login-Named Entries:** Every user entry is `uid=<username>`, so it holds one `uid`. On an existing host the next deploy moves the entry of a user whose inventory key differs from its username (the platform administrator) to that DN and repoints its group values; XWiki keeps the profile page it created under the old name.
- **Full Names:** A user entry's `cn` is the user's full name. A deploy replaces a `cn` that equals the inventory key and leaves every other `cn` as it is. An application that copies the name only when it creates an account, such as Friendica, keeps the name of an existing account.
- **Socket Node Label:** In swarm every host of this role labels its node `LDAP.SERVER.NODE_LABEL=true` (`ldap-socket`), because only these hosts hold the bind-mount source of the `ldapi` socket that host-side clients such as the RBAC sync timer read. A service declares `node_label: "{{ LDAP.SERVER.NODE_LABEL }}"` in its `meta/services.yml` to run next to the directory, as the `cron` service of [web-app-nextcloud](../web-app-nextcloud/README.md) does. In the HA form every host of this role runs an instance, so such a service always finds one beside it. With more than one host and a single instance, both can still land on different labelled hosts. A label stays on a node that leaves the role.
- **Directory Editor ACL:** Members of the `web-app-lam` and `web-app-phpldapadmin` administrator groups get write access to the data tree, `userPassword` included, so LAM and phpLDAPadmin can set and reset passwords; a changed ACL is applied to an existing directory as well.
- **Sign-in Log:** The server writes every bind to its container log, which reaches the journal under the tag `svc-db-openldap`. Three lines with the same `conn=` number belong together: `ACCEPT` names the address of the client (for [public LDAPS](#public-ldaps) that of the relay), `BIND` the account and `RESULT` the outcome, where `err=49` is a wrong password or an unknown account.
- **High availability on Kubernetes:** Three instances on three servers, one of them takes the writes, see [below](#high-availability-on-kubernetes).

## User Password Update Policy

By default, LDAP user passwords are updated on every deployment run.

To set a password only once (on initial user creation), set this flag per user:

```yaml
users:
  alice:
    password: "..."
    password_update: false
```

With `password_update: false`, existing LDAP users keep their current password on later runs.

## Public LDAPS

`services.openldap.network.public: true` opens LDAPS on `ports.public.ldaps` (636) through the stream module of openresty, which terminates TLS with the certificate of the role's domain and relays plain LDAP to slapd:

- In compose, openresty runs on the host network and relays to the port OpenLDAP publishes on the loopback (`ports.local.ldap`).
- In swarm, OpenLDAP publishes no port. Its overlay declares `stream_relay` in `meta/networks.yml`, so openresty and OpenLDAP share the network `openldap-relay` on its pinned subnet and no other role joins it. Openresty publishes 636 in host mode on its node and relays to `openldap:<ports.internal.ldap>`, which the resolver of `stream{}` looks up per connection. The relay leaves the openldap overlay and the trusted proxy addresses of the LDAP clients as they are.

Until the swarm path has its live proof, a swarm deploy with the switch on stops: this role right after its run-once flag, and every other role as soon as it looks up the networks of openresty or OpenLDAP, openresty itself and every proxied application included.

## Email Addresses

The inventory address only seeds an entry: a deploy writes it into `mail` of an entry that holds no `mail` and never changes an address the entry already holds. A changed inventory `email` therefore does not reach an existing user. Change an existing user's address in the Keycloak console, or in the directory through LAM or phpLDAPadmin.

Under the `mailbox` email policy of `web-app-keycloak`, the deploy applies the mailbox layout to every entry. It attaches `infinitoMailboxUser`, keeps the current `mail` of an entry as its `infinitoSecondaryMail` when that address lies outside `DOMAIN_PRIMARY` and the entry holds no secondary address yet, and then sets `mail` to `<uid>@<DOMAIN_PRIMARY>`. An entry without a kept address gets the inventory address as secondary address, which is seeded the same way, once. An account created at runtime, for example by Keycloak, gets its mailbox address within milliseconds from [sys-ctl-mtn-mailbox-watch](../sys-ctl-mtn-mailbox-watch/README.md). That service follows the data backend through the `syncprov` overlay, which every deploy loads.

## High availability on Kubernetes

The directory runs on Kubernetes, on the cluster [svc-k3s-member](../svc-k3s-member/) builds. It keeps the logins, the passwords, the schemas and the groups of Compose.

**Pods.** Three instances from the image of the role run on three servers, each with a volume of `services.openldap.cluster.storage` on its own server. Each copies from the two others and calculates `memberOf` itself. Beside each server process runs the elector of the Swarm form, here with a Lease of Kubernetes as the lock. Only the holder of the Lease takes writes. No pod runs as root, none has a capability, and the root file system is read-only.

**The name of the directory.** The cluster knows its directory by a random name, the variable `GENERATION` of the StatefulSet. An instance keeps it in a folder of that name on its volume, with the file `complete` once it holds everything. The instances also use the name as their login among each other, so one with another directory cannot mix in.

**An instance never founds a directory.** One that has no complete copy, because its disk is lost or new, copies all entries first. Until then it opens no port, so no app and no other instance can ask it. When no other instance holds the directory, it waits. Only two things bring a directory in: the first deploy, after all three instances said that they hold none, and a restore. When all three volumes are lost, a deploy stops before its first change and asks for the restore.

**How an app gets in.**

- The app connects to `openldap.svc-db-openldap.svc`, with the port, the login and the password it has under Compose.
- This address leads to a small HAProxy on the server of the app, or on another server while that one has none. The proxy asks every instance whether it is the writer. When the writer moves, the proxy closes the old connections, and the app connects again. A login uses the same address, so it fails while there is no writer.
- Only the apps that use this directory reach the proxy, on the port of LDAP only. No app reaches an instance.
- A new password of the apps works after one deploy. The instances restart one after the other, so the old one is refused then and its connections are closed.
- A new password among the instances (`secrets.credentials.etcd_password`) ends all of them together, because they could not copy from each other during a change one by one. The writes wait until they are back.
- Public LDAPS is refused: nothing in the cluster takes it from outside.

**What can be lost.** An instance copies a write a moment after the writer confirmed it. When the server of the writer is lost, the last confirmed writes can be lost with it, in one span of `services.openldap.cluster.loss_seconds` at most. Once that server is back with its disk, its instance hands these writes to the others. For this it saves its progress with every write. A writer that does not reach the API closes for writes at most 10 seconds after its last contact, without the network. Another one takes the Lease after 15 seconds at the earliest, so a writer that is cut off is closed before the next one opens. A pod that ends closes for writes first and waits until another instance has its last entry, so a planned change loses nothing.

**Connections to a lost server.** The server changes none of its settings while it waits to send something, so an old connection to a lost server could keep an instance from opening or closing for writes until the kernel gives up after 15 minutes. Therefore it closes a connection that takes nothing for `services.openldap.cluster.send_seconds`. An app that stops reading in the middle of a large answer loses its connection as well, and has to ask again. The buffers of a connection are small (`send_buffer`, `receive_buffer`), so an instance that copies slowly is not taken for a lost one. One on a very slow disk may still lose its connection during its first copy. It then goes on by itself and only takes longer. A server that does not end within `leave_seconds` is ended by force.

**The program that picks the writer stands still.** The cluster asks every ten seconds whether it has gone on lately. After about a minute without a sign it starts the pod again, and another instance takes over. An instance that still copies or repairs its data has not started that program yet, so a slow start ends nothing.

**A writer that hung.** When the server of the writer hangs and wakes up later, another instance may hold the Lease by then. The elector closes its instance in its next look, after 2 to 4 seconds. Until then the old writer still confirms writes, but only for clients whose proxy hung on the same server. The other instances copy these writes too, and where both sides changed the same entry, the later change counts.

**What the writer does not check.** It does not check that another instance copies from it. When it is the last one that runs, it takes writes that lie on its disk only, as the Swarm form does. An instance that fills itself again compares its copy with the instances it reaches, and one is enough. If that one lagged behind the writer, the last entries arrive as soon as the writer is reachable.

**What it needs.** The deploy checks the cluster before its first change and names what is missing: three servers that take pods, the storage class of `services.openldap.cluster.storage_class`, a network that enforces its rules, and a cluster that holds no data of another release line of Debian. The cluster of a customer is refused: `modes.kubernetes.own_cluster` in `meta/services.yml` says so.

**A deploy while a server is lost.** Two servers that answer are enough once the instances exist. New settings, a new image and new passwords wait: Kubernetes renews an instance only while all others run. The deploy names what waits and goes on with the rest. Run it once more when all three are back. The password among the instances always waits for the third server, because all instances have to end together for it.

**A server that never comes back.** [Remove the server](../svc-k3s-member/README.md#operations) with `make k3s-forget-server host=<name>`. The command gives up its instance together with its volume, but only while an instance on another server takes the writes. The instance then starts on another server and copies the directory. If the server is in the wrong hands, change the password of the administrator of the directory, the one among the instances, and those of all users: the directory holds their hashes.

**Backup and restore.** [svc-bkp-kubernetes-2-local](../svc-bkp-kubernetes-2-local/) saves the whole directory with `slapcat`, with passwords and groups. The [guide](../../docs/administration/kubernetes.md#restore-) has the commands. The restore loads the backup into the last instance, beside the directory in use. Only when that reported success, one call gives the cluster the new name. Then the instances restart one after the other: the last one opens the new directory, and the others copy it.

A restore that breaks off before this one call leaves the old directory in use, and nothing happens later. Run it again with `--no-safety-backup`: it removes what the first one left. One that breaks off after the call needs nothing, because Kubernetes finishes the change. Run no deploy of the role during a restore: whichever comes second stops with a message, and the restore has to be run again. `kubectl rollout status statefulset/openldap --namespace svc-db-openldap` shows when it is done.

**All disks lost and no backup.** To begin with an empty directory, delete the cluster and deploy again. The deploy brings the users and groups of the inventory back, but nothing that was added later:

```bash
kubectl --namespace svc-db-openldap delete statefulset openldap
```

An instance that still holds a directory keeps this command harmless: the deploy asks all three, and takes over the one it finds.

**Planned move of the writer.** `kubectl drain` moves the writer away first. While one instance is missing, Kubernetes refuses to empty a second server.

**How long the writes wait.** The time runs from the fault to the first confirmed write of a new connection. For a planned change it is the longest time a client got no answer. Measured on three k3s 1.37.4 servers without a worker, which shared one machine with four processors, with two copies of the name service. The image could not be built there, so the instances ran the same `slapd` 2.6.10 of Debian 13 with the programs of the role beside it.

| What happens | Target | Rounds | Measured |
|---|---|---|---|
| The server of the writer is dead | 90 s | 5 | 46 to 53 s |
| The server of the writer hangs | 90 s | 1 | 57 s |
| The server of the writer is cut off | 90 s | 1 | 16 s |
| Two servers are lost, and one comes back | 300 s | 1 | 85 s |
| The pod of the writer is gone | 30 s | 2 | 5 to 18 s |
| The proxy of the app is gone | 10 s | 1 | 0.4 s |
| Planned change, per move of the writer | 10 s | 2 | 2.1 to 3.0 s |

No confirmed write was missing in any of these 13 rounds.

**The fault test.** `python -m utils.roles.db.faults --engine openldap` causes one fault several times, as described in the [guide of the central PostgreSQL](../svc-db-postgres/README.md#high-availability-on-kubernetes). Its clients write entries with rising numbers and read them back. A round fails when a confirmed write is missing that was confirmed more than `loss_seconds` before the end of the old writer, or by the next one. When the writer lives on, none may be missing.

**Limits.** The limits listed below "Limits of the HA form today" hold here, too: the deploy moves no entry to its username, writes the inventory address into `mail`, and applies no mailbox layout.

## High Availability on Swarm (alpha)

Listing three or more Swarm nodes in the `svc-db-openldap` inventory group renders the HA form. One host keeps the standalone form unchanged (no elector, no etcd); two hosts render HA but warn that there is no drain safety.

| Tier | On one node loss | Writes during the gap | Stale writer fence |
|---|---|---|---|
| best-effort | target: at most 10 s of writes, merged last-writer-wins by `entryCSN` (not guaranteed) | stop until a new writer is elected | read-only at the renew deadline, 10 s |

How it works:

- Every host runs one instance `openldap-<host-id>`, pinned to its node, with N-way multi-provider syncrepl to every peer (`olcMultiProvider: TRUE`). `memberOf` is excluded from replication; memberof (with `olcMemberOfAddCheck: TRUE`) and refint run on every instance.
- `cn=config` is rendered by Ansible per instance as LDIF and delivered as a versioned Swarm config. The entrypoint rebuilds `slapd.d` from it on every start, so a re-cloned instance configures itself without an Ansible run and always boots with the data database read-only. A configuration change rolls the instance.
- `olcServerID` is a SHA-256 hash of the host-id mapped into 1–4095. The deploy fails when two hosts in the group collide; rename one.
- slapd listens on 1389 as the unprivileged `openldap` user. HAProxy keeps the `openldap` name on port 389, so applications keep `ldap://openldap:389`.
- Each instance runs the writer elector as a second process under `tini`. It competes for an etcd lease (15 s lease, 10 s renew deadline, 2 s retry) only after its initial syncrepl refresh, sets `olcReadOnly: FALSE` over `ldapi` on winning and serves `GET /writer` (200 only while it holds the lease and slapd is writable). If the elector exits, slapd stops and the container restarts read-only.
- The elector's etcd user `openldap-elector` is restricted to `/infinito/openldap/`; its password is delivered as a Docker secret, and the etcd CA as a Docker config.
- Ansible provisions data by piping LDIF into `ldapmodify`/`ldapadd -Y EXTERNAL -H ldapi:///` inside the current writer. `ldapsm` over the network and the host `ldif` bind mount are not used in the HA form.

Fences, in order:

1. the old writer's own read-only switch at the renew deadline;
2. HAProxy marking it down when `/writer` answers 503 or stops answering;
3. a new writer counting only once it holds the lease.

Accepted residual risk: a frozen old writer may accept up to 10 s (the renew deadline) of writes, merged last-writer-wins by `entryCSN`.

A change of the administrator password restarts one instance after another, and an instance with the old password and one with the new password do not replicate with each other. Until the last restart of that deploy, new writes sit only on the writer; afterwards every instance receives them. When such a deploy stops halfway, you MUST run it again at once: until it has ended, losing the host of the writer loses those writes.

Networks and hardening:

- The application-facing `openldap` overlay is joined only by HAProxy. Instances, HAProxy and the elector's `/writer` share the stack-scoped, encrypted `internal` overlay (`meta/networks.yml` `internal.subnet`); the instances also join the etcd overlay. No port is published.
- HAProxy runs the official image as its non-root user with a read-only root filesystem, no stats page and a local admin socket. Exception: it alone sets `net.ipv4.ip_unprivileged_port_start=389`, because it listens on 389; the other engines' endpoints use unprivileged ports and set no sysctl.
- Sizing: one instance reserves 1 GiB (limit 1.5 GiB), the elector included. The per-node arithmetic for all engines is in the `svc-db-postgres` README.

Constraints:

- ppolicy and `olcLastBind` must not be enabled while more than one instance serves: both turn binds into writes that bypass `olcReadOnly`. The deploy asserts this.
- Keycloak's LDAP `connection_pooling` stays `false`; logins fail during the writer gap.
- Custom schemas live in `OPENLDAP_SCHEMAS` (`vars/main.yml`) and are rendered as static LDIF. Migrating refuses, and prints the dropped schema names, when the live `cn=config` holds a schema the rendered configuration would drop.

Limits of the HA form today:

- An existing user entry still named by its inventory key is not moved to its username, and group members are not repointed; migrate only directories whose entries are already named by username.
- The mailbox layout of the `mailbox` email policy (mailbox class, secondary address, `<uid>@DOMAIN_PRIMARY` as `mail`) is not applied.
- This role loads neither the RBAC sync timer nor the mailbox watch and turns neither seed on or off, so under the `mailbox` policy accounts created at runtime get no mailbox address.

### Runbooks

- **Migrate from standalone:** add the hosts to the group and re-run. The instance hosts must also be in the `svc-bkp-volume-2-local` group: the deploy backs the engine up before it changes anything, aborts when the backup fails, and refuses to start the migration when no backup host is configured. The deploy checks the live schemas, stops the standalone slapd, starts the original host's instance on the legacy volume as the first provider, puts HAProxy under the old name and lets the new instances clone themselves through a syncrepl refresh. This is a short planned write outage, not zero-downtime.
- **Rolling change:** a change to an instance's image, command, environment, resources, placement, secrets, configs or bind mounts is rolled by the deploy, a `cn=config` change included, because it ships as a new versioned Swarm config: before the stack deploy, `sys-svc-compose` compares each instance's rendered spec with the running one and moves the other changed instances to their rendered spec one at a time, each converged and healthy before the next, then the writer last; its SIGTERM turns it read-only and releases the lease, and a peer takes over.
- **Replace a node:** forget the dead node, list the replacement host in the group and re-run; its empty instance clones itself before its elector competes.
- **Replacing hosts:** change one host per deploy, and deploy again only when every running instance is healthy and holds the directory. The deploy stops before its first change to OpenLDAP when more than one running instance would leave, or when no majority of the running instances would stay with a directory; of two instances, one has to stay. Unlike the other engines, one instance alone acknowledges a write, so look at the replication before you take a host off the list. When hosts are gone for good, remove their services with `docker service rm` on the first manager and re-run.
- **The health gate fails during a migration:** while none of the added instances was ever healthy, they hold no write that the original host lacks. Remove their services with `docker service rm` on the first manager, take all added hosts off the group and go on with **Back to standalone** from its step 4, without a backup to restore: `openldap_data` on the first manager holds every write, and a backup only holds the older ones. Before you list them again, remove `openldap_data_<host-id>` and `openldap_config_<host-id>` on the added hosts. No test covers this way back yet.
- **Back to standalone:** several instances never become one in place; go through backup and restore. An instance leaves a read-only `cn=config` in `openldap_config`, and a file copy that was made in the HA form holds it too, so the deploy refuses to start the standalone form on it. Run the `docker service` commands on the first manager. No test covers this way back yet.
  1. Stop the write endpoint with `docker service scale --detach=false openldap_openldap=0`. From now on nobody writes, so the backup of the next step misses nothing.
  2. On each instance host run `resolve-db-primary openldap openldap`. Only the host of the writer prints a container id. Start the backup unit there; `systemctl list-unit-files 'svc-bkp-volume-2-local*'` prints its name. Go on only when it succeeds.
  3. Remove the services of all instances with `docker service rm`, and restore this backup into `openldap_data` on the first manager.
  4. Remove the services of all instances that are left, the volume `openldap_config` and the file `.instance.lock` in `openldap_data` on the first manager.
  5. List only the first manager and re-run. The standalone form then writes a new `cn=config` and keeps the entries.

## Developer Notes

For the LDAP variable tree, DN layout, attribute SPOT, and the rules for pairing LDAP attributes with OIDC claims, see [ldap.md](../../docs/contributing/design/iam/ldap.md).

## Further Resources

- [Bitnami OpenLDAP](https://hub.docker.com/r/bitnami/openldap)
- [phpLDAPadmin Documentation](https://github.com/leenooks/phpLDAPadmin/wiki/Docker-Container)
- [LDAP Account Manager](https://github.com/LDAPAccountManager/docker)
- [RBAC Wikipedia](https://de.wikipedia.org/wiki/Role_Based_Access_Control)
