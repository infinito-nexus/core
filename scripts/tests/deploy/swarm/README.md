# Swarm deploy test harness

Simulates a full Docker Swarm cluster on a single CI runner (or host via
`make swarm-zombie` / `make roundtrip`) and deploys one application
through it end to end: provision an inventory, deploy every variant
round with the in-deploy Playwright e2e, run the backup+restore DR drill
between rounds, then prove state survives a worker reschedule.

The cluster consists of privileged systemd containers on a dedicated lab
bridge (`192.168.244.0/24`, MTU 1400): three swarm nodes (1 manager +
2 workers), a non-swarm NFSv4 server serving the shared volume storage,
and a non-swarm backup host for the DR drill. The node image
([`compose/swarm/Dockerfile`](../../../../compose/swarm/Dockerfile))
bakes python3 + dnsmasq and masks the zfs boot units the parent image's
userland enables; the containers and the lab network are declared
in [`compose/swarm/compose.yml`](../../../../compose/swarm/compose.yml) (project
`${SWARM_NAME}`, backup host behind the `drill` profile) and started by
one `docker compose up` in `routine/01_bootstrap.sh`. Lab DNS is provisioned
by `compose/swarm/playbook.yml` over `ansible_connection: docker` (Ansible never
uses ssh here); swarm init/join itself happens inside the deploy via the
`svc-swarm-node` role, not in any bring-up script.

## Kubernetes 🛞

With `INFINITO_DEPLOY_MODE=kubernetes` the same lab runs a k3s cluster in place of the swarm.
It always has 3 control servers and 1 worker, so losing one server leaves a majority.
[`kubernetes.override.yml`](../../../../compose/swarm/kubernetes.override.yml) gives these four containers a cgroup namespace of their own and volumes for the data of k3s, because the kubelet works neither on the runner's cgroup tree nor on an overlay filesystem.

[`utils.tests.kubernetes.matrix`](../../../../utils/tests/kubernetes/matrix.py) deploys one pinned variant and deploys it again as an update.
A CI row names every role that does not run in this mode in `disable`. A start by hand has to do the same; the validation of the inventory lists the roles that are missing there.
The drain, the steps 05 to 08 and the backup drill of the Docker volumes exist only for swarm.

The run of `svc-ai-tika` then tries what this mode promises:

- [`playbook-lab-kubernetes.yml`](../../../../playbook-lab-kubernetes.yml) applies OpenResty and Tika a second time, which may change nothing. From the backup host, which is no part of the cluster, it asks OpenResty on ports 80 and 443 of every server. It calls `exec`, `logs`, `inspect` and `restart` of the container wrapper for both, and expects that both namespaces refuse a pod with root.
- [`customer.py`](../../../../utils/tests/kubernetes/customer.py) follows the [guide for a customer's cluster](../../../../docs/administration/kubernetes.md) from the backup host, which is no part of the cluster. It takes away the version, the storage class, the network policies, the way in, a right and the level of Pod Security one after the other, and expects each time that the check names it. In the end it deploys Tika with the small account.
- [`test_three_servers.py`](../../../../roles/sys-ctl-mtn-cert-renew/tests/integration/python/test_three_servers.py) renews the certificate of OpenResty on all servers while a client asks each of them all the time. It does so with every server on, with one server off, with a new pod that does not start and with a renewal that is killed halfway. It runs last, because it removes the namespace of OpenResty.

The run of `svc-bkp-kubernetes-2-local` has Typesense beside it, an app with a volume.
[`playbook-lab-kubernetes-backup.yml`](../../../../playbook-lab-kubernetes-backup.yml) writes a marker into that volume, starts the backup, changes the marker, runs `recover.py` and compares the marker with the one that was saved.
With `SWARM_LAB_CONSUMER=<role>` it has that app beside it instead. [`playbook-lab-kubernetes-database.yml`](../../../../playbook-lab-kubernetes-database.yml) then does the same with the app's database in the central MariaDB. After that it takes the volumes of all instances away and restores the app into the empty engine.

[`make test-kubernetes-data`](../kubernetes/data/run.sh) starts this lab for MariaDB, OpenLDAP, PostgreSQL or Redis and tries what it promises for its data. [`utils.tests.kubernetes.data`](../../../../utils/tests/kubernetes/data.py) names the faults of each part.

The filesystem of the matrix row reaches Docker's data in the containers, not the data of k3s.
The job summary says "not reached" for that reason, and that the drawn vulnerability engine scanned nothing.

## Flow

```mermaid
flowchart TB
    subgraph infra["🥾 Cluster bring-up (per matrix app)"]
        direction TB
        topo["🗺️ utils/topology/base + export<br/>SPOT node names + NFS paths → GITHUB_ENV"]:::infra
        cluster["🐝 01_bootstrap.sh<br/>host side: pre-clean, compose build + up<br/>all 5 nodes + lab network, sudo .deb build"]:::infra
        boot["🧱 compose/swarm/playbook.yml (over docker connection)<br/>systemd wait, NFS-export wipe,<br/>lab DNS, repo + .deb install on every node"]:::infra
        topo --> cluster --> boot
    end

    subgraph deploy["🚀 Matrix deploy (per variant round)"]
        direction TB
        prov["📋 02_provision_inventory<br/>per-round inventory + extend_inventory + write_extras"]:::deploy
        tgt["🎯 target-reset --lab --node ...<br/>recreate the shared target, join it to the lab at .20,<br/>hand every swarm node a key"]:::deploy
        dep["📦 deploy round N: swarm init/join (svc-swarm-node)<br/>+ docker stack deploy + Playwright e2e"]:::deploy
        conv["✅ 03_wait_converge + 04_verify_reachable"]:::deploy
        purge["🧽 purge_stacks (between rounds)"]:::deploy

        subgraph drill["🔐 routine/backup/base.sh (DR drill, once, after round 1)"]
            direction TB
            s1["1️⃣ seed markers into the live NFS volume<br/>and the manager secrets"]:::drill
            s2["2️⃣ trigger backup units<br/>volume + secrets @ manager, nfs-2-local @ NFS server"]:::drill
            s3["3️⃣ locate the generation holding the marker<br/>3️⃣b assert the volume repo is fresh + non-empty<br/>(its NFS-backed volumes are excluded by design)"]:::drill
            s4["4️⃣ pull to the backup host<br/>remote-2-local over the user-backup ssh wrapper,<br/>then drop the nfs server's generation"]:::drill
            s5["5️⃣ space gate: pulled tree + watchdog floor,<br/>du breakdown on failure; then LUKS loop 'USB'<br/>via the local-2-device unit"]:::drill
            s6["6️⃣ full disaster: stack rm incl. consumer stacks, verified after the update pass"]:::drill
            s7["7️⃣ wipe the pulled tree, recover device → local root<br/>(luksOpen; the device holds the only copy left)"]:::drill
            s8["8️⃣ wipe the live export (marker proven gone),<br/>recover root → export, restore NFS coherence"]:::drill
            s9["9️⃣ delete the marker server-side, recover the volume<br/>through its NFS-mounted mountpoint, re-verify on the<br/>server; recover the host secrets"]:::drill
            s1 --> s2 --> s3 --> s4 --> s5 --> s6 --> s7 --> s8 --> s9
        end

        prov --> tgt --> dep --> conv --> drill --> purge
    end

    subgraph chaos["💪 Reschedule chaos (after the matrix)"]
        direction TB
        seed["🌱 05_seed_content<br/>marker on the NFS volume"]:::chaos
        drain["🩸 06_drain_worker<br/>drain the app's worker, force reschedule"]:::chaos
        assert["🔎 07_assert_state<br/>marker survived + app reachable on new node"]:::chaos
        page["🌍 08_assert_proxy_page<br/>proxy still injects Matomo (MediaWiki only)"]:::chaos
        seed --> drain --> assert --> page
    end

    subgraph teardown["🧹 Always"]
        direction TB
        diag["📊 collect: diagnostics / playwright reports +<br/>workflow-level recursive container.py rescue snapshot"]:::teardown
        clean["🗑️ utils/clean/teardown (kill nodes + lab network)"]:::teardown
        diag --> clean
    end

    subgraph lab["🌐 Lab bridge 192.168.244.0/24 (MTU 1400)"]
        direction LR
        nMgr["👑 swarm-mgr-01 (manager)<br/>stacks, volume-2-local, user-backup, sshd"]:::mgr
        nW1["⚙️ swarm-wrk-01 (worker)"]:::wrk
        nW2["⚙️ swarm-wrk-02 (worker)"]:::wrk
        nNfs["📦 nfs-server (non-swarm)<br/>NFS export, nfs-2-local, sshd"]:::nfsnode
        nBkp["💽 backup-host (non-swarm)<br/>deployed remote-2-local + local-2-device units,<br/>LUKS device"]:::bkpnode
        nTgt["🎯 shared target (.20, alias target)<br/>the stack's target service, joined per round"]:::bkpnode
    end

    infra --> deploy --> chaos --> teardown

    cluster -->|▶️ compose up all 5| nMgr & nW1 & nW2 & nNfs & nBkp
    boot -->|🌐 hosts + dnsmasq| nMgr & nW1 & nW2 & nNfs
    boot -->|📥 repo + .deb install| nMgr & nW1 & nW2 & nNfs & nBkp
    tgt -->|🎯 recreate + docker network connect| nTgt
    dep -->|🚀 swarm init/join + docker stack deploy| nMgr
    s2 -->|⏱️ trigger volume + nfs units| nMgr & nNfs
    s4 -->|⬇️ pull backup@source| nBkp
    s7 -->|♻️ wipe + recover export| nNfs
    s8 -->|🚀 redeploy| nMgr
    seed -->|🌱 marker on export| nNfs
    drain -->|🩸 drain a worker| nMgr
    clean -->|🗑️ kill + remove| nMgr & nW1 & nW2 & nNfs & nBkp

    nMgr -. 📨 schedules app tasks .-> nW1 & nW2
    nMgr -. 💾 NFS-backed volumes .-> nNfs
    nW1 -. 🔗 NFS mount .-> nNfs
    nW2 -. 🔗 NFS mount .-> nNfs
    nBkp -. 🔑 pull over ssh .-> nMgr & nNfs

    classDef infra fill:#f3f7fb,stroke:#d6e2ee,color:#455a64;
    classDef deploy fill:#f3f9f4,stroke:#d9ecdc,color:#455a64;
    classDef drill fill:#fbf6f0,stroke:#eee1cf,color:#455a64;
    classDef chaos fill:#fbf4f4,stroke:#eed9d9,color:#455a64;
    classDef teardown fill:#f7f8f9,stroke:#e3e6e9,color:#455a64;
    classDef mgr fill:#f6f3fb,stroke:#e0d7ee,color:#455a64;
    classDef wrk fill:#f8f4fa,stroke:#e6dcec,color:#455a64;
    classDef nfsnode fill:#f1f8f6,stroke:#d5e7e2,color:#455a64;
    classDef bkpnode fill:#fbf3f6,stroke:#eed9e2,color:#455a64;
    style infra fill:#ffffff,stroke:#e6e6e6;
    style deploy fill:#ffffff,stroke:#e6e6e6;
    style drill fill:#ffffff,stroke:#e6e6e6;
    style chaos fill:#ffffff,stroke:#e6e6e6;
    style teardown fill:#ffffff,stroke:#e6e6e6;
    style lab fill:#ffffff,stroke:#e6e6e6;
```

The drill proves the `svc-bkp-*` chain forward through the DEPLOYED
systemd units (nfs on the export host, volume + secrets on the manager when
the app's include closure pulls those roles in, remote pull + device sync on
the backup host) and every
`recover.py` back (device -> local root -> NFS export, docker volume and
host secrets into the live system paths), with marker files that must
survive the whole loop: the matrix update pass boots the recovered stack
and `verify_recovered_marker.sh` asserts the marker on the live volume. It
reuses the round-1 stack instead of spinning a dedicated cluster, and skips
cleanly when the app declares no NFS-flagged volume. The backup host is started by `routine/01_bootstrap.sh` (drill
profile) and receives its two roles via `extend_inventory`; the pull
trust (backup keypair) and the device mount/target/source come from
`utils/tests/swarm/write/extras.py`, while
`remote-2-local.backup_providers` is derived per round by
`utils/tests/swarm/backup_repos.py` from the same placements
`extend_inventory` turns into inventory groups, and reaches the deploy
through the provisioner's host_vars merge.

## Scripts

The sequenced flow lives in [`routine/`](routine/), the naming SPOT in `utils/topology/`,
shared helpers in `utils/`, and
the cluster declaration (image, containers, network, DNS play) in
`compose/swarm/` + `compose/swarm/compose.yml`.

| Stage | Script | Purpose |
|---|---|---|
| loop | `scripts/tests/deploy/distros.sh` | SPOT: run the drill once per distro in random order under the shared time budget, then table every outcome (✅ passed / ❌ failed / 🟦 skipped) into the job summary |
| loop | `routine/00_one.sh` | the whole drill for one distro; collect + teardown run from its `EXIT` trap |
| bring-up | `utils/topology/base.sh` | SPOT: node names + NFS export/state paths (sourced, not run) |
| bring-up | `utils/topology/export.sh` | write the topology SPOT into `$GITHUB_ENV` |
| bring-up | `compose/swarm/compose.yml` + `compose/swarm/Dockerfile` | declare the 5 node containers, node image + lab network (compose SPOT) |
| bring-up | `compose/swarm/kubernetes.override.yml` | Kubernetes lab only: cgroup namespace and k3s volumes of the 4 cluster nodes |
| bring-up | `routine/01_bootstrap.sh` | host side: pre-clean, `compose build` + one `compose up`, sudo `.deb` build, then the play |
| bring-up | `compose/swarm/playbook.yml` | node side over docker connection: systemd wait, NFS-export wipe, lab DNS, repo + `.deb` install |
| deploy | `routine/02_provision_inventory.sh` | provision the per-round inventory |
| deploy | [`target.py`](../../../../cli/administration/deploy/development/target.py) via `matrix.py` | reset the shared [target](../../../../compose/target/README.md) before every round: recreate it, join it to the lab at host `.20` under the alias `target`, give the manager and both workers a root key at `INFINITO_TARGET_KEY` |
| deploy | `routine/03_wait_converge.sh` | wait for every stack service to converge |
| deploy | `routine/04_verify_reachable.sh` | probe the app is reachable in-cluster |
| deploy | [`room.py`](../../../../utils/tests/swarm/room.py) via `matrix.py` | prune the manager and both workers before the backup host deploys, since every node shares the disk of the runner |
| deploy | `routine/backup/base.sh` (+ per-host routines in [`routine/backup/`](routine/backup/)) | backup+restore DR drill between rounds |
| deploy | `utils/clean/purge_stacks.sh` | remove prior-round stacks, their vhosts on the stack host and their volumes between rounds |
| chaos | `routine/05_seed_content.sh` | seed a marker on the NFS volume |
| chaos | `routine/06_drain_worker.sh` | drain the app's worker + force reschedule |
| chaos | `routine/07_assert_state.sh` | assert the marker + reachability survived |
| chaos | `routine/08_assert_proxy_page.sh` | MediaWiki with Matomo only: ask the proxy for a wiki page as often as there are replicas, a sample because the proxy picks the replica, and assert the Matomo script inside its head element and no content security policy in a meta element |
| teardown | `utils/collect/diagnostics.sh` | write stack/service diagnostics on failure, one file per topic under the rescue dir |
| teardown | `utils/collect/kubernetes.sh` | the same for a Kubernetes lab: the k3s journal and the pod logs of every node and the tables of `kubectl`, never its descriptions, because those show the passwords of the apps |
| teardown | `../utils/rescue/index.sh` | list the collected rescue tree so a reader knows what the artifact holds |
| teardown | `utils/collect/playwright_reports.sh` | pull Playwright reports from the manager into `/tmp/playwright-artifacts/<distro>/<app>` |
| teardown | `utils/collect/topology_summary.sh` | render the node list + service placement into `$GITHUB_STEP_SUMMARY` |
| teardown | `utils/clean/teardown.sh` | kill the nodes, disconnect the shared target, remove the lab network |
| teardown | `utils/release.sh` | local runs: copy the act job's rescue and Playwright artefacts to the host, then run `utils/clean/teardown.sh` and remove the act outer container unless `keep=true` |
| iterate | `sync/role.sh` | `make swarm-role-sync`: refuse unless the manager and exactly one act job container of this worktree run, then run [`utils/tests/swarm/sync.py`](../../../../utils/tests/swarm/sync.py) in that container: `playbook-sync.yml` for the app's group on the round inventory, with the round's extra vars; a fresh `make swarm-zombie` without `keep=true` stays the gate |
| helper | `utils/_context.sh` | per-app facts (entity, service, NFS volume, probes) |
| helper | `utils/unmount/nfs_mounts.sh` | best-effort NFS unmount before node removal |
| helper | `utils/unmount/host_state.sh` | release the host mount of the shared state so the next cycle cannot inherit it |
| recovery | `utils/clean/all.sh` | reap leftover clusters across every cluster id |
| recovery | `utils/clean/stale_nfs.sh` | recover stale in-namespace NFS mounts |

The matrix orchestrator
(`utils/tests/swarm/matrix.py`) drives the deploy stage
per variant round; `routine/00_one.sh` drives the surrounding stages for one
distro, and the workflow `.github/workflows/call-test-deploy.yml` drives the
distro loop. Run one app locally with
`make swarm-zombie app=<id>` or the whole matrix via `make roundtrip`. Both
copy the rescue bundle to the host through `utils/release.sh` and then
release the cluster; `keep=true` keeps it for inspection.

Before act starts, `make swarm-zombie` runs a disk pre-flight
([`swarm_preflight.py`](../../../../cli/meta/ci/swarm_preflight.py)): it prints
the include set the provision step derives for the round, pruned by `disable=`
as the provision step prunes it, with the `min_storage` each role declares, and
refuses when that total plus the watchdog floor exceeds the lowest free space
of Docker's data root and the roots the watchdog samples, so a round that never
fit fails in seconds instead of at the watchdog an hour in. The total is a
heuristic: it leaves out the roles `extend_inventory` adds per host and a
disable list of the CI matrix row, and `min_storage` mixes image bytes with
data reservations. `preflight=false` skips it. A host-mode-only role such as
`svc-bkp-volume-2-local` has no swarm row of its own; it rides on a host row,
and [`host_rows.py`](../../../../cli/meta/ci/host_rows.py) ranks the rows whose
include set carries it by that same declared storage, lightest first
(`python -m cli.meta.ci.host_rows --provides container_backup --mode swarm`).
A light host does not carry every subject kind the role's own restore cycle
handles, such as the Discourse launcher container, so keep one heavy host for
the final or CI round.
