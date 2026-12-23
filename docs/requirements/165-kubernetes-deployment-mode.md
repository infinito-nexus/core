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
- The plan for database clusters on Kubernetes (branch `k8s-db-plan`, October 2026) covers the data tier and leaves application rendering to a later requirement. This is that requirement. The plan's mode trigger, inventory groups and rule of a closed mode set apply here as well.
- The backend in `utils/kubernetes` translates every role variant without a cluster. Measured on 2026-12-23 over all 344 variants: 201 become manifests, and their 2280 objects pass strict schema validation for Kubernetes 1.37.4. The other 143 variants of 59 roles are refused with a recorded reason. The largest group, 39 variants of 14 roles, binds a folder that the deploy writes itself; one change in the translator can solve all of them.

## Decisions

| Topic | Decision | Why, and what was rejected |
|---|---|---|
| Source of truth | The rendered compose file, translated by the backend in `utils/kubernetes` | No role gets a second definition. The backend also covers start order, one-off jobs, storage classes and a memory check. `kompose` loses `extra_hosts`, network aliases, `sysctls` and `ulimits`; a Helm chart per role would double the maintenance. |
| Unknown options | An error, never a silent drop. Options without effect are named as a warning. | A dropped option shows up weeks later as a broken app. |
| Distribution | k3s with embedded etcd, exact version pinned, traffic between servers encrypted with `--flannel-backend=wireguard-native`; a customer's cluster is used only through its API | Small (2 GB per server documented), enforces network policies by default. Its default network is not encrypted, while Swarm's is. Talos replaces the whole operating system; RKE2 needs twice the memory. |
| Bundled parts | Traefik and ServiceLB off | openresty takes ports 80 and 443. |
| Entry point | `svc-prx-openresty` runs inside the cluster, on at least two servers | Its Lua pipeline has no counterpart in any gateway. Keeping it on one host in compose was dropped: that host would be a single point of failure, and a customer's cluster gives no access to its hosts. ingress-nginx is retired since March 2026. |
| Namespaces | One per role, named like the role id | Matches one stack per role today; rights and policies end at the role. |
| Names between roles | Explicit names of the form `<service>.<role>.svc`, as the lookups already return them | DNS search domains were dropped: with two providers that both hold a `redis`, the first one wins and receives the credentials. |
| Services | A stable cluster address where a compose service declares its ports, a headless Service where it declares none | Clients that remember an address keep working when a pod moves. Making every Service headless was dropped for that reason. A port that a role uses but does not declare fails on the first deploy. |
| Network policy | Deny by default. The provider lists its consumers by namespace name, taken from the service registry, and opens only its shared network on the declared ports | A label that the consumer sets on itself was dropped: anyone who may label a namespace would get in, and the provider's private services would be open too. |
| Storage | App volumes go to a replicated class, database volumes to the local disk of their server, because the database cluster copies the data itself. An inventory map names the real storage classes. Services of one role that share a volume run on the same server; a class for shared access is needed only where they run several copies | 22 of the 102 roles with a named volume share one between services, Nextcloud, GitLab and Mastodon among them. One NFS server, as under Swarm, would stop every app when it fails. Candidate for the own cluster is Longhorn (documented minimum: 3 servers with 4 CPUs and 4 GiB each); a customer's cluster brings its own classes. |
| Configuration and secrets | All of it becomes immutable Secrets named by content; encryption at rest is switched on when the cluster is created | Rendered config files often hold passwords. k3s does not encrypt by default. External Secrets with OpenBao is rated alpha and stays out for now. |
| Images | Built outside the cluster, pushed to a registry that every server can reach, referenced by the digest that the push returned | Asking the registry for the digest later would let a foreign push win. Kaniko is archived; BuildKit in the cluster conflicts with the strict pod level. |
| `container exec` | The wrapper sends a Kubernetes target to `kubectl exec` | One place instead of 97 roles. |
| Applying | Namespace and network policies first, workloads after them; `kubectl apply --server-side`; objects of the role that are gone from the new set are deleted, volumes never | A pod that starts before its policy is unprotected for a moment. `kubectl`'s own pruning by ApplySet is still alpha. |
| Databases | PostgreSQL through CloudNativePG. MariaDB and OpenLDAP keep the writer elector they have under Swarm, with a Kubernetes Lease as its lock. Redis through its operator after a pilot, with the own Sentinel setup as the fallback | The databases must survive the loss of a server. The MariaDB operator was dropped: failover bugs [1628](https://github.com/mariadb-operator/mariadb-operator/issues/1628) and [2013](https://github.com/mariadb-operator/mariadb-operator/issues/2013) are open, and the second lets the data of two servers drift apart. |
| CI | Compose, Swarm and Kubernetes are spread over the variants of a role like the other axes, with a random start. In pull request 4638 a Kubernetes run is started by hand after every push | Every mode is covered over time without a third full pass. |

### Roles that do not fit as they are

Decided by the operator on 2026-12-22, one by one.

| Role | Decision | Consequence |
|---|---|---|
| `svc-runner` | Stays on its own server, as today | It starts a full Docker with all rights for every CI job. That server is not part of the cluster. |
| `svc-ai-agent-broker` | In the first release | It starts one agent per user through Docker today and needs a second backend that creates pods. |
| `svc-ai-agent-orchestrator` | Included, without Docker | It uses Docker only to read the load of a container on a developer machine, so that reading is left out. |
| `web-app-bigbluebutton` | Left out; Jitsi is offered instead | Its containers come from BigBlueButton's own Docker project, which the translator never sees. |
| `web-app-proxmox` | Left out | It is bound to one server and its virtualisation, and does not run under Swarm either. |
| `web-app-matrix` | The compose flavour is used | The default flavour runs a second Docker with all rights inside one container. |

## Acceptance Criteria

### Slice 1: one simple app, end to end

- [ ] `DEPLOYMENT_MODE` resolves to `kubernetes` when the inventory has hosts in `svc-k3s-member`; an inventory with Swarm and Kubernetes groups fails validation.
- [ ] Every lookup and filter that branches on the mode has a `kubernetes` arm or raises. None falls back to compose.
- [ ] A role opts in with `modes.kubernetes.enabled: true` in its `meta/services.yml`. A missing entry means disabled, and naming such a role in a Kubernetes inventory fails validation.
- [ ] `roles/svc-k3s-member` installs a pinned k3s with secrets encryption, without Traefik and ServiceLB, and changes nothing on a second run.
- [ ] The translator turns the rendered stack of a role into objects that pass strict schema validation and a server-side dry run.
- [ ] One app without a database is reachable through openresty over TLS, and its Playwright suite is green in GitHub CI.
- [ ] A second deploy with the same input restarts no pod.
- [ ] An option removed from the role removes its object from the cluster and leaves every volume in place.

### Slice 2: an app with database and login

- [ ] `container exec` works against a pod, including `-i`, `-e` without the value in any process list, and the exit code. A user switch that the pod cannot do fails with a message that names the role.
- [ ] Images built during the deploy are pulled by every node from the internal registry.
- [ ] One app with PostgreSQL and Keycloak login is green in CI, including its login and logout specs.
- [ ] Backup and restore of its volume and its database are proven with a marker written before the backup.

### Slice 3: a server fails

- [ ] PostgreSQL, MariaDB, Redis and OpenLDAP run as clusters over three servers, with their own requirement based on the plan in `k8s-db-plan`.
- [ ] On three servers, killing any one of them leaves the entry point, the apps and the databases usable. The interruption is measured per part and documented.

### Slice 4: a customer's cluster

- [ ] The same deploy works against a cluster that is reachable only through its API, without access to its servers.
- [ ] A document names what the customer's cluster must provide: storage classes, enforced network policies, image access, a way in from outside and the rights of the deploy account.

### Slice 5: all apps

- [ ] Every role is either green in CI on Kubernetes or listed with the reason why it is not possible.
- [ ] The agent broker starts, lists and stops the agent of a user as a pod in a namespace of its own for agents. Its service account may do this in that namespace only, and every agent pod runs in the sandbox runtime.
- [ ] Matrix runs in its compose flavour on Kubernetes, and choosing the other flavour fails validation.
- [ ] A Kubernetes installation runs no role in compose, except `svc-runner` on its own server outside the cluster. Naming an impossible role fails validation.
- [ ] A guide describes the move of an existing installation through backup and restore.

### Security, from slice 1

Based on the design review by Security 2.0 of 2026-12-22 (findings F1 to F15). Each criterion has a test in CI.

Before slice 1 is merged:

- [ ] Pods run without root, with a read-only root filesystem, no added capabilities, the default seccomp profile and no service account token.
- [ ] Every exception names its reason in the role's `meta/services.yml`, and a lint fails without one.
- [ ] An exception covers only its own workload: an admission policy refuses a second root pod and every host-network pod in the same namespace. No namespace gets the level `privileged` (F3).
- [ ] Every compose key, nested ones included, is translated, named as a warning or refused; the process limit of a role holds inside its pod (F6).
- [ ] A pod that connects at once on its first start reaches neither another namespace nor its server (F7).
- [ ] No pod mounts `docker.sock`.
- [ ] No secret value appears in a command line, a log or a non-Secret object.

Before slice 2 is merged:

- [ ] A consumer reaches the provider's shared service and none of its private ones, such as a local Redis (F1).
- [ ] A namespace that labels itself as a consumer gets no access (F8).
- [ ] The proxy reaches only the proxied port of roles with a vhost (F2).
- [ ] No pod reaches the storage, registry, kubelet or API ports of any server, its own included (F4).
- [ ] A marker sent between pods on two servers is not readable on the server network (F5).
- [ ] `container exec` leaves no secret in the process list or the API audit log (F14).

Later, low severity: node label under a protected prefix (F11), keyed content hashes (F12), one collision check per kind of object (F13), digest from the push (F15). F9 and F10 are settled by the decisions above: explicit names, and no Docker on cluster servers.

## Risks to settle in slice 1

| Risk | How it is settled |
|---|---|
| Docker and k3s on one host | Dropped as a requirement: cluster servers run no Docker. Building images needs Docker only on the machine that deploys. |
| Requests from the host | Dropped as well: the proxy is a pod, so its namespace is the allowed caller. |
| The entry point needs a public address that moves when a server dies | Compare the k3s service load balancer, kube-vip and DNS with several addresses in the CI lab. |
| The backend does not yet emit network policies, Pod Security levels, a non-root default or image digests | Add them in slice 1; the security criteria above are the measure. |
| Many images start as root or write into their own root filesystem | The first run per role shows it. `web-app-mini-qr`, for example, rewrites its page on start. |
| `web-svc-collabora` asks for `SYS_ADMIN` and turns seccomp and AppArmor off | The [vendor's Kubernetes setup](https://sdk.collaboraonline.com/docs/installation/Kubernetes.html) needs no added rights and no root, only its own seccomp profile on every server. The own cluster installs that profile with the server; a customer's cluster must provide it. Refused until then. |
| `web-app-pihole` asks for `NET_ADMIN` | The [vendor](https://docs.pi-hole.net/docker/) needs it only when Pi-hole is the DHCP server, and the role publishes no DHCP port. The right is dropped from the role for every mode, once its compose deploy is green without it. |
| About 20 roles run `exec` as another user, which `kubectl exec` cannot do | Decide per role: run the pod as that user, or switch inside the container. |
| The CI job limit | Kubernetes takes places in the existing rotation and adds no rows. |

## Procedure

- The laptop runs no cluster. Clusters run in GitHub CI; unit tests of the translator run anywhere.
- Each slice is one pull request, reviewed by a model other than the author.

## See Also

- [023 - Docker Swarm Deployment with NFS-backed Shared Volumes](023-docker-swarm-nfs.md)
- [Deployment Modes](../contributing/design/deployment-modes.md)
