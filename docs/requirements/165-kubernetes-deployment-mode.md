# 165 - Kubernetes as the third deployment mode

A company runs its wiki, chat and shop on three servers, and one night one of them dies. Today someone has to get up and repair it; with this change the other two servers take over the apps by themselves, using Kubernetes, the tool most larger companies already know for this. The person who installs Infinito.Nexus only picks another mode in the inventory, and every app role stays as it is.

## User Story

As a platform administrator, I want to deploy the existing application roles onto a Kubernetes cluster so that apps move to a healthy server by themselves, without a second set of role definitions to maintain.

## Status of the goals

Answered by the author of pull request [4638](https://github.com/infinito-nexus/core/pull/4638) and by the operator on 2026-12-22.

| Goal | Value |
|---|---|
| Audience | Companies with three or more servers; customers with their own cluster are planned in |
| Swarm | Compose, Swarm and Kubernetes are all kept |
| Cluster | Both from the start: one that Infinito.Nexus installs, and one the customer already runs |
| First release | Every app, except those that are not possible on Kubernetes |
| Node loss | Apps, databases and the entry point survive the loss of one server from the first release. An app may be away for a few minutes |
| Apps that need root | Allowed as an exception with a written reason |
| Existing data | No automatic move; a guide based on backup and restore (answered as unsure) |
| Mixed operation | No: in a Kubernetes installation everything runs in Kubernetes |
| First real use | An own test server. Until then every test cluster runs in GitHub CI |
| Collaboration | The work happens in pull request [4638](https://github.com/infinito-nexus/core/pull/4638). It inherits from the database HA pull request [1346](https://github.com/infinito-nexus/core/pull/1346), which is merged into it again and again |

The slices below are the order of work. They are not releases.

## Findings

Counted on `main` at `ed91c3b3` by a static scan of all 138 roles with a compose template. The groups are an estimate until a role has been deployed.

| Group | Roles | Meaning |
|---|---|---|
| Ready | 53 | Need only the shared backend |
| Small | 67 | Also need role-level work: `exec` as another user, bind mounts, extra engine commands, added rights |
| Special | 18 | Need `docker.sock`, host network, devices or privileged mode, or are not enabled under Swarm either |

- Every deploy under Swarm already works from one fully rendered compose file, so a backend can start there instead of in 138 templates.
- 97 roles call `container exec`, 842 times in total. A lint sends every target through `lookup('container_address')`, and every call goes through the project's own `container` wrapper.
- `docker stack config` resolves override files, `env_file` entries and durations, and needs no running Swarm.
- [Requirement 168](168-database-clusters-on-kubernetes.md) covers the database clusters. This requirement covers everything they stand on, and how the apps are rendered.
- The backend in `utils/kubernetes` translates every role variant without a cluster. Measured on 2026-12-23 over all 344 variants: 228 become manifests, and their objects, more than 3850 with over 900 network policies among them, pass strict schema validation for Kubernetes 1.37.4. The other 116 variants of 52 roles are refused with a recorded reason. By roles, the largest groups are a path of the server that the deploy does not write, such as the model cache (9 roles), a port open to everyone beside the entry point, such as SSH and mail (8), a `ulimit` (5), the central databases, whose clusters are slice 3 (5), and a network of its own kind, such as the one of the host (4).
- A folder that the deploy writes and the app only reads becomes Secrets, up to 8 MiB per folder. A folder the app writes to needs a volume. Jitsi and the CDN have such folders, and so has the flavour of Matrix that is left out.
- Docker fills an empty volume with the files the image holds at that path. Kubernetes mounts it empty. A step before the app copies them, with the image of the app itself. As with Docker, a volume that holds anything is left alone, and one the app emptied is filled again.
- In a deployment with self-signed certificates every container gets the root certificate as a file and the variables that point to it, as under Swarm. A program that reads neither has to name the file itself.
- Discourse, Grafana and Loki join a network that their compose file names by hand. No role registers as its provider, so no policy can be derived, and the translator refuses these variants instead of cutting the connection silently.
- Measured on 2026-12-24 on three servers and one worker, as containers on one machine whose kernel has no WireGuard, so without encryption between the servers: Tika, Socialhome and the logout service start and answer. Seven more apps did so on a single server. Tika answers again 136 seconds after its server is killed. Without the server of the name service no app finds another by name for 377 seconds, as long as CoreDNS keeps the 300 seconds Kubernetes waits by default for a lost server. `svc-k3s-member` therefore sets `KUBERNETES_NODE_LOSS_SECONDS` for every pod that names no time of its own. With it the names are back after 114 to 141 seconds. While one server is lost, OpenResty goes on answering on ports 80 and 443 of the others, and the app behind it is back after 108 seconds. The image of the one test role that builds one lay on every server. A server whose disk was full for a moment takes apps again five minutes after the space is back, because `svc-k3s-member` asks for 6 percent of free space instead of the 15 percent of k3s. The deploy itself stops on that machine at the missing encryption, so these apps were applied step by step with its modules, and OpenResty ran without IPv6 and Lua.

## Decisions

| Topic | Decision | Why, and what was rejected |
|---|---|---|
| Source of truth | The rendered compose file, translated by the backend in `utils/kubernetes` | No role gets a second definition. The backend also covers start order, one-off jobs, storage classes and a memory check. `kompose` loses `extra_hosts`, network aliases, `sysctls` and `ulimits`; a Helm chart per role would double the maintenance. |
| Unknown options | An error, never a silent drop. Options without effect are named as a warning. | A dropped option shows up weeks later as a broken app. |
| Distribution | k3s with embedded etcd, exact version pinned, traffic between servers encrypted with `--flannel-backend=wireguard-native`; a customer's cluster is used only through its API | Small (2 GB per server documented), enforces network policies by default. Its default network is not encrypted, while Swarm's is. Talos replaces the whole operating system; RKE2 needs twice the memory. |
| Bundled parts | Traefik off, [ServiceLB](https://docs.k3s.io/networking/networking-services) on | openresty replaces Traefik. ServiceLB gives it ports 80 and 443 on every server through a Service of type `LoadBalancer`, the same object a customer's cluster answers with its own load balancer. Opening the ports on the pod itself was dropped: the Pod Security level `baseline` forbids it. kube-vip was dropped: it needs a spare address in the network of the servers, which many hosting providers do not give. |
| Entry point | `svc-prx-openresty` runs inside the cluster, one copy on every server. The DNS names of the apps list the addresses of all servers. It is the only role with ports that are open to everyone | Its Lua pipeline has no counterpart in any gateway. Keeping it on one host in compose was dropped: that host would be a single point of failure, and a customer's cluster gives no access to its hosts. ingress-nginx is retired since March 2026. |
| Namespaces | One per role, named like the role id | Matches one stack per role today; rights and policies end at the role. |
| Names between roles | Explicit names of the form `<service>.<role>.svc`, as the lookups already return them | DNS search domains were dropped: with two providers that both hold a `redis`, the first one wins and receives the credentials. |
| Services | A stable cluster address where a compose service declares its ports, a headless Service where it declares none | Clients that remember an address keep working when a pod moves. Making every Service headless was dropped for that reason. A port that a role uses but does not declare fails on the first deploy. |
| Network policy | Deny by default. The provider lists its consumers by namespace name, taken from the service registry, and opens only its shared network on the declared ports | A label that the consumer sets on itself was dropped: anyone who may label a namespace would get in, and the provider's private services would be open too. |
| Storage | App volumes go to a replicated class, database volumes to the local disk of their server, because the database cluster copies the data itself. An inventory map names the real storage classes. Services of one role that share a volume run on the same server; a class for shared access is needed only where they run several copies | 22 of the 102 roles with a named volume share one between services, Nextcloud, GitLab and Mastodon among them. One NFS server, as under Swarm, would stop every app when it fails. Candidate for the own cluster is Longhorn (documented minimum: 3 servers with 4 CPUs and 4 GiB each); a customer's cluster brings its own classes. |
| Configuration and secrets | All of it becomes immutable Secrets named by content; encryption at rest is switched on when the cluster is created | Rendered config files often hold passwords. k3s does not encrypt by default. External Secrets with OpenBao is rated alpha and stays out for now. |
| Images | Built outside the cluster and named by their content. In the own cluster one server imports the image and the others fetch it from there through the [registry mirror of k3s](https://docs.k3s.io/installation/registry-mirror); every server then holds it, so an app can move without any registry. A customer's cluster takes images from a registry that every server can reach, referenced by the digest that the push returned | An own registry would need a stable address, storage and access rules, and would stop every move when it fails. Asking a registry for the digest later would let a foreign push win. Kaniko is archived; BuildKit in the cluster conflicts with the strict pod level. |
| Process limit | One limit for every pod, 4096 (`KUBERNETES_POD_PIDS_LIMIT`), the highest value a role asks for. The own value of a role, mostly 64 to 1024, is not enforced on Kubernetes | The kubelet of the pinned release has one limit for all pods of a server. Lowering it at the start of each container was dropped: that limit counts per user on the whole server, so it would hit neighbours and protect less. Kubernetes 1.38 brings a [limit per pod](https://kubernetes.io/docs/concepts/policy/pid-limiting/) as an alpha feature that is off by default; it replaces this rule once it is stable. |
| `container exec` | The wrapper sends a Kubernetes target to `kubectl exec` | One place instead of 97 roles. |
| Applying | Namespace and network policies first, workloads after them; `kubectl apply --server-side`; workloads of the role that are gone from the new set end before the new ones start, its other objects are deleted at the end, volumes never. A volume that exists keeps its class and never shrinks; it grows where its class can | A pod that starts before its policy is unprotected for a moment. A renamed service and its predecessor must never write to one volume. `kubectl`'s own pruning by ApplySet is still alpha. |
| Databases | PostgreSQL through CloudNativePG. MariaDB and OpenLDAP keep the writer elector they have under Swarm, with a Kubernetes Lease as its lock. Redis through its operator after a pilot, with the own Sentinel setup as the fallback | The databases must survive the loss of a server. The MariaDB operator was dropped: failover bugs [1628](https://github.com/mariadb-operator/mariadb-operator/issues/1628) and [2013](https://github.com/mariadb-operator/mariadb-operator/issues/2013) are open, and the second lets the data of two servers drift apart. |
| CI | Compose, Swarm and Kubernetes are spread over the variants of a role like the other axes, with a random start. In pull request 4638 a Kubernetes run is started by hand after every push | Every mode is covered over time without a third full pass. |

### Roles that do not fit as they are

Decided by the operator one by one, on 2026-12-22 and, for Discourse, on 2026-12-23.

| Role | Decision | Consequence |
|---|---|---|
| `svc-runner` | Stays on its own server, as today | It starts a full Docker with all rights for every CI job. That server is not part of the cluster. |
| `svc-ai-agent-broker` | In the first release | It starts one agent per user through Docker today and needs a second backend that creates pods. |
| `svc-ai-agent-orchestrator` | Included, without Docker | It uses Docker only to read the load of a container on a developer machine, so that reading is left out. |
| `web-app-bigbluebutton` | Left out; Jitsi is offered instead | Its containers come from BigBlueButton's own Docker project, which the translator never sees. |
| `web-app-proxmox` | Left out | It is bound to one server and its virtualisation, and does not run under Swarm either. |
| `web-app-matrix` | The compose flavour is used | The default flavour runs a second Docker with all rights inside one container. |
| `web-app-discourse` | Built once, then the finished image is handed to the cluster | Discourse supports only its own build tool, which needs Docker on the machine that builds. The forum itself then runs as a pod and survives the loss of a server. |

## Acceptance Criteria

### Slice 1: one simple app, end to end

- [ ] `DEPLOYMENT_MODE` resolves to `kubernetes` when the inventory has hosts in `svc-k3s-member`.
- [ ] An inventory with Swarm and Kubernetes groups fails validation.
- [ ] Every lookup and filter that branches on the mode has a `kubernetes` arm or raises. None falls back to compose.
- [ ] A role runs on Kubernetes only with `modes.kubernetes.enabled: true` in its `meta/services.yml`; a missing entry means disabled.
- [ ] Naming a disabled role in a Kubernetes inventory fails validation.
- [ ] `roles/svc-k3s-member` installs k3s in the pinned version.
- [ ] The cluster it creates encrypts its Secrets at rest.
- [ ] The cluster runs no Traefik.
- [ ] openresty answers on ports 80 and 443 of every server.
- [ ] The log of openresty shows the address of the visitor, as it does under Compose.
- [ ] A second run of the role changes nothing.
- [ ] The translator turns the rendered stack of a role into objects that pass strict schema validation and a server-side dry run.
- [ ] One app without a database is reachable through openresty over TLS.
- [ ] The Playwright suite of that app is green in GitHub CI.
- [ ] A second deploy with the same input restarts no pod.
- [ ] An update stops the old pod of a service before the new one starts, as Swarm does. The entry point is the only exception.
- [ ] An update of the entry point starts the new pod of a server before the old one stops.
- [ ] The websites stay reachable when openresty refuses its new configuration.
- [ ] An option removed from the role removes its object from the cluster.
- [ ] A volume stays when the option that brought it is removed from the role.
- [ ] A new volume starts with the files its image holds at that path.
- [ ] A file the app deleted from its volume does not come back when the pod starts again, as long as the volume holds anything else.
- [ ] A deploy after a failed one-off job runs that job again.
- [ ] A pod trusts the certificate authority of a deployment with self-signed certificates.

### Slice 2: an app with database and login

- [ ] `container exec` against a pod passes on the input (`-i`).
- [ ] `container exec` against a pod passes on the variables (`-e`).
- [ ] `container exec` against a pod ends with the exit code of the command.
- [ ] A user switch that the pod cannot do fails with a message that names the role.
- [ ] `container inspect` answers for a pod as it does for a container.
- [ ] `container logs` shows the log of a pod.
- [ ] `container restart` starts a pod anew.
- [ ] An image built during the deploy is on every server of the cluster afterwards.
- [ ] A pod of a built image starts on another server while the server that built it is down.
- [ ] One app with PostgreSQL and Keycloak login is green in CI, including its login and logout specs.
- [ ] A marker written into its volume before the backup is back after the restore.
- [ ] A marker written into its database before the backup is back after the restore.

### Slice 3: a server fails

- [ ] PostgreSQL runs as a cluster over three servers.
- [ ] MariaDB runs as a cluster over three servers.
- [ ] Redis runs as a cluster over three servers.
- [ ] OpenLDAP runs as a cluster over three servers.
- [ ] On three servers, killing any one of them leaves the entry point usable after five minutes at most.
- [ ] On three servers, killing any one of them leaves the apps usable after five minutes at most.
- [ ] On three servers, killing any one of them leaves the databases usable after five minutes at most.
- [ ] On three servers, killing any one of them leaves the apps able to find each other by name after five minutes at most.
- [ ] The volume of an app on a dead server is released without anyone's help, early enough for those five minutes.
- [ ] A server that is only cut off from the others writes nothing more to a volume that was released from it.
- [ ] A CI run measures the interruption of each part.
- [ ] The document of the mode names the measured interruption of each part.

### Slice 4: a customer's cluster

- [ ] The same deploy works against a cluster that is reachable only through its API, without access to its servers.
- [ ] A document names what the customer's cluster must provide: storage classes that release the volumes of a dead server by themselves, enforced network policies, image access, a way in from outside, a limit of 4096 processes per pod, which Kubernetes does not set by itself, and the rights of the deploy account.
- [ ] A deploy to a customer's cluster says that it cannot confirm the process limit.
- [ ] The deploy account gets no `nodes/proxy` right to read that limit, because that right is as good as running commands in every pod of the server.

### Slice 5: all apps

- [ ] Every role is either green in CI on Kubernetes or listed with the reason why it is not possible.
- [ ] The agent broker starts the agent of a user as a pod in a namespace of its own for agents.
- [ ] The agent broker lists the pods of the agents.
- [ ] The agent broker stops the pod of an agent.
- [ ] The broker's service account may do this in that namespace only.
- [ ] Every agent pod runs in the sandbox runtime.
- [ ] Matrix runs in its compose flavour on Kubernetes.
- [ ] Choosing the other flavour of Matrix fails validation.
- [ ] A Kubernetes installation runs no role in compose, except `svc-runner` on its own server outside the cluster.
- [ ] Naming an impossible role fails validation.
- [ ] A guide describes the move of an existing installation through backup and restore.

### Security, from slice 1

Based on the design review by Security 2.0 of 2026-12-22 (findings F1 to F15). Each criterion has a test in CI.

Before slice 1 is merged:

- [ ] Pods run without root.
- [ ] Pods run with a read-only root filesystem.
- [ ] Pods get no added capabilities.
- [ ] Pods run with the default seccomp profile.
- [ ] Pods get no service account token.
- [ ] Every exception names its reason in the role's `meta/services.yml`, and a lint fails without one.
- [ ] An exception covers only its own workload: an admission policy refuses a second root pod in the same namespace (F3).
- [ ] An admission policy refuses every pod with the network of its server in a namespace with an exception (F3).
- [ ] No namespace gets the level `privileged` (F3).
- [ ] Every compose key, nested ones included, is translated, named as a warning or refused (F6).
- [ ] The render refuses a pod whose containers together ask for more processes than the cluster grants one pod (F6).
- [ ] Each server of the own cluster keeps process numbers for itself (F6).
- [ ] Each server of the own cluster evicts pods before it runs out of process numbers (F6).
- [ ] Every container has a memory limit (F6).
- [ ] A pod that connects at once on its first start reaches neither another namespace nor its server (F7).
- [ ] No pod mounts `docker.sock`.
- [ ] No secret value appears in a command line, a log or a non-Secret object.

Before slice 2 is merged:

- [ ] A consumer reaches the provider's shared service (F1).
- [ ] A consumer reaches none of the provider's private services, such as a local Redis (F1).
- [ ] A namespace that labels itself as a consumer gets no access (F8).
- [ ] The proxy reaches only the proxied port of roles with a vhost (F2).
- [ ] An app sees the address of the visitor, also when visitors arrive on another address of the server than the other servers do.
- [ ] A pod that sends an `X-Forwarded-For` of its own to the entry point does not change the address an app sees.
- [ ] No pod reaches the storage, registry, kubelet or API ports of any server, its own included (F4).
- [ ] A marker sent between pods on two servers is not readable on the server network (F5).
- [ ] `container exec` leaves no secret in the process list or the API audit log (F14).

Later, low severity: node label under a protected prefix (F11), keyed content hashes (F12), one collision check per kind of object (F13), digest from the push (F15). F9 and F10 are settled by the decisions above: explicit names, and no Docker on cluster servers.

## Risks to settle in slice 1

| Risk | How it is settled |
|---|---|
| Docker and k3s on one host | Dropped as a requirement: cluster servers run no Docker. Building images needs Docker only on the machine that deploys. |
| Requests from the host | Dropped as well: the proxy is a pod, so its namespace is the allowed caller. |
| The entry point must stay reachable when a server dies | Every server answers, and DNS lists them all; a browser tries the next address. Prove in the CI lab that this works, and that the address of the visitor arrives. Behind a router that translates addresses it does not arrive. |
| A dead server keeps its volumes | Kubernetes lets a pod leave a lost server after the 60 seconds the backend sets, but [detaches its volume by force only after another six minutes](https://kubernetes.io/docs/concepts/cluster-administration/node-shutdown/#storage-force-detach-on-timeout), too late for the five minutes of slice 3. The storage has to end the lost pods itself. Longhorn can, but [its default is to do nothing](https://longhorn.io/docs/1.13.1/references/settings/#pod-deletion-policy-when-node-is-down). Measure it on three servers in slice 3, with a server that is off and with one that is only cut off. |
| New Let's Encrypt certificates | The DNS challenge, which is the default, needs no file on the proxy. The webroot challenge lays its answer on one server only while the proxy runs on all of them, so the role refuses it on Kubernetes. |
| Renewed Let's Encrypt certificates | A timer renews them on one server, and only the next deploy brings them to the proxy. The renewal has to apply the proxy again, which brings a new Secret and rolls its pods, before the first production cluster. |
| The backend enforces the Pod Security level `baseline`, not yet `restricted`, and emits neither a non-root default nor image digests | Add them in slice 1; the security criteria above are the measure. |
| Prometheus scrapes Gitea, Jenkins, Matrix and OpenBao, and Grafana and Loki read from Prometheus, over a network named by hand | Register these connections in `meta/networks.yml`, so that the policy follows from the registry as for every other provider. |
| Many images start as root or write into their own root filesystem | The first run per role shows it. `web-app-mini-qr`, for example, rewrites its page on start. |
| The step that fills a new volume runs as root where the role names no user | It holds only the rights to copy files with their owners. It runs as the user of the app as soon as the role names one, so it ends with the last role that names none. An image without a shell cannot run it, and neither can one that holds files the user of the app may not read. The pod then stops before the app starts, and the deploy names the reason. Pods that share a volume would fill it at the same time, so whoever builds shared volumes lets one go first. |
| `web-svc-collabora` asks for `SYS_ADMIN` and turns seccomp and AppArmor off | The [vendor's Kubernetes setup](https://sdk.collaboraonline.com/docs/installation/Kubernetes.html) needs no added rights and no root, only its own seccomp profile on every server. The own cluster installs that profile with the server; a customer's cluster must provide it. Refused until then. |
| `web-app-pihole` asks for `NET_ADMIN` | The [vendor](https://docs.pi-hole.net/docker/) needs it only when Pi-hole is the DHCP server, and the role publishes no DHCP port. The right is dropped from the role for every mode, once its compose deploy is green without it. |
| About 20 roles run `exec` as another user, which `kubectl exec` cannot do | The wrapper switches inside the container when the pod runs as root, and refuses otherwise. Such a role then runs its pod as that user. |
| The CI job limit | Kubernetes takes places in the existing rotation and adds no rows. |

## Procedure

- The laptop runs no cluster. Clusters run in GitHub CI; unit tests of the translator run anywhere.
- Each slice is one pull request, reviewed by a model other than the author.

## See Also

- [023 - Docker Swarm Deployment with NFS-backed Shared Volumes](023-docker-swarm-nfs.md)
- [Deployment Modes](../contributing/design/deployment-modes.md)
