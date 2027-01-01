# k3s

## Description

[k3s](https://k3s.io/) is a complete, certified Kubernetes in one program. Kubernetes runs apps on several servers and moves them to a healthy server when one of them fails.

## Overview

This role turns the hosts of the group `svc-k3s-member` into one Kubernetes cluster. As soon as that group has a host, every app of the inventory is deployed to Kubernetes instead of Compose or Swarm. An app that does not run on Kubernetes yet stops the deploy before it starts. The switch `modes.kubernetes.enabled` in the `meta/services.yml` of an app shows whether it runs there.

The hosts that also belong to `svc-k3s-server` are the control servers. They store the state of the cluster and decide what runs where. Every change needs a majority of them, so the group holds 1 host, or an odd number of at least 3. With 3 control servers the cluster keeps working when any one of them is lost. All other hosts only run apps.

A cluster that already exists, for example at a customer, is not touched by this role. It is named in the group `svc-k8s-api` instead.

```mermaid
flowchart TB
    subgraph servers["Control servers: svc-k3s-server"]
        S1["Server 1<br/>founds the cluster"]
        S2["Server 2"]
        S3["Server 3"]
    end
    N["Other nodes<br/>only run apps"]

    S1 <-->|state| S2
    S2 <-->|state| S3
    S1 <-->|state| S3
    servers -->|"assign apps"| N
```

## Features

- **Pinned release:** The program and the images of the cluster itself are downloaded in one fixed version and refused when their checksum does not match. Every server keeps the archive of the images and reads it at each start of k3s, so none of them has to come from a registry.
- **Leaves a slow server:** A download that stays below `services.member.download.bytes_per_second` for `services.member.download.seconds` is broken off, and so is one whose server falls silent. Then the next source is asked, the fastest one first, and every source `services.member.download.rounds` times. k3s publishes these files with their checksums at one address, its releases on GitHub, so the lists `sources_*` and `images_sources_*` hold one entry each, and a broken download asks the same address again. Lower the rate for a server whose own connection is slower.
- **Safe founding:** The first control server founds the cluster only when no other control server already holds one. If one of them does not answer, the run stops instead of founding a second cluster beside the first. The servers keep the order of the inventory, because the first one is the entry of the cluster.
- **Own address between servers:** A control server tells the others `k3s_node_ip`, because the firewall lets no server in on the address for visitors.
- **Two secrets:** A node that only runs apps gets a secret that cannot admit a control server.
- **Encrypted at rest:** Passwords and keys are encrypted in the state of the cluster. The run fails when they are not.
- **Encrypted in transit:** Traffic between apps on different servers runs through WireGuard. The run fails when it does not.
- **Closed ports:** The internal ports of the cluster accept only its own servers, and only on `k3s_node_ip`. An app reaches the kubelet and the node ports, which ask for a sign-in or lead to other apps, but not the ports of the control servers. No host outside the cluster reaches the address of a pod or a Service.
- **Shared images:** An image that a role builds is handed to one server, and the others fetch it from there. No registry has to run, and the image stays available when a server is lost.
- **Names outlive a server:** The name service of the cluster runs in two copies on two servers, so the apps still find each other while one server is lost. `services.member.name_service_copies` holds the number. A question that goes to the lost copy gets no answer, so the pods of the apps wait one second per try instead of five. When fewer servers answer while this role is deployed, the cluster runs one copy per server that does, until the role is deployed again.
- **Way in on every server:** A Service of type `LoadBalancer` answers on each server, so an app stays reachable when one of them is lost. List the addresses of all servers in the DNS records.
- **Bounded processes:** No pod can start more than `KUBERNETES_POD_PIDS_LIMIT` processes, and each server keeps some process numbers for itself, so a runaway app cannot take it down.
- **Sandbox for agents:** When an app of the inventory needs it, every server gets [gVisor](https://gvisor.dev/), the release [svc-virt-kata](../svc-virt-kata/README.md) pins. Each server restarts k3s once for it, one after the other. The cluster offers it as the RuntimeClass `SANDBOX_RUNTIME`. An app that names this runtime starts in it or not at all, because the run fails when a server does not offer it, or when a small pod that starts in it finds the kernel of its server. A cluster without such an app loads nothing and changes nothing, and one that had such an app keeps the runtime.
- **Room on each server:** A server moves pods away when a disk or its process numbers run low, see `K3S_EVICTION_THRESHOLDS`. All thresholds are set together, because the kubelet forgets the others when it is given only one. After a full disk the small margin of `K3S_EVICTION_MARGINS` lets pods in again, because the one k3s sets is so large that a disk that was full for a moment would keep the server without apps.
- **One at a time:** A new release or configuration restarts one server after the other, each only when the one before is ready again. The run stops at the first one that does not come back, so the majority stays up. Only a report younger than the restarted k3s counts as ready, because the cluster keeps the last report of a server that died.
- **Runs in a container:** With `DOCKER_IN_CONTAINER` k3s leaves the size of the connection table alone, because only the host may change it and k3s would stop.

## Requirements

- Each control server needs 2 CPUs and 2 GB of memory for k3s itself, plus what the apps need.
- The clock of all servers must agree, and they must reach each other on TCP 2379, 2380, 5001, 6443 and 10250 and on UDP 51820.
- No host of the cluster may be in the group `svc-net-wireguard`, because both need the UDP ports 51820 and 51821.
- Set `k3s_node_ip` for a host whose default route does not lead to the other servers. It must be the first IPv4 address of its interface, because the network of the pods announces that one to the other servers.
- Set `k3s_public_ip` for a host that visitors reach on another address than the one of its default route. On an address the cluster does not know, the apps see a pod instead of the visitor, and rules that allow only certain addresses fail. The address must be on an interface of the host. Behind a router that translates addresses, that is the one on this side of the router.
- Set `networks.internet.dns` when the apps should ask your own name server. Otherwise they ask `NETWORK_PUBLIC_DNS_RESOLVERS`, the public name servers of Cloudflare and Google.

## Operations

The administrator of the cluster works on a control server, where `kubectl` needs no further setup:

```bash
kubectl get nodes
kubectl get pods --all-namespaces
```

A pod leaves a lost server after `KUBERNETES_NODE_LOSS_SECONDS`. A changed value reaches the apps with their next deploy. The pods of the cluster itself, the name service among them, keep the old one until they are created anew with `kubectl --namespace kube-system rollout restart deployment`.

A deploy ends at the first host it cannot reach. While a server is lost, leave it in the inventory, leave it out of the run and name the apps to deploy:

```bash
infinito administration deploy dedicated <inventory> --limit 'all:!<lost server>' --id <app>
```

A server counts as lost when the cluster does not hear it and its SSH port does not answer the machine that runs the deploy. No app reaches it as part of the internet: the deploy closes the addresses the cluster knows of it, and every range the rules of earlier deploys closed. A server that was in no deploy before has no such range, so list a new one only once it answers. The lost server gets no images. The cluster calls a dead server ready for 40 seconds more, and until then such a deploy stops because it cannot reach the server. Deploy `svc-k3s-member` itself when all its servers are back, because its firewall needs the address of each. A deploy works on the first host of `svc-k3s-server`. When that one is lost, name another control server first there until it is back.

A server that is lost for good is removed with one command. Run it where `kubectl` reaches the cluster, for example on another control server:

```bash
make k3s-forget-server host=<name>
```

The command also removes the volumes of the central databases on this server, because Kubernetes would wait for them for ever. It changes nothing while Kubernetes calls the server ready, while its SSH port answers, or while a database on it has no writer on another server. Name another SSH port with `args="--ssh-port <port>"`. When it breaks off, run it again. Then install the replacement under the same or a new name, list it in both groups and run the deploy again. It joins the existing cluster, and the databases copy their data to it.

Empty the disk of a removed server before you switch it on in this network again. In a test with k3s 1.37.4 a removed control server that started with its old disk did not join the cluster and started no database. Its log said `the member has been permanently removed from the cluster`. A server that only runs apps was not tested. If somebody else may hold the disk, change every password of the inventory: the databases on it hold the data and the logins of the apps in plain form, and the store of a control server holds every Secret.

## Further Resources

- [k3s documentation](https://docs.k3s.io/)
- [Installer of k3s](https://github.com/k3s-io/k3s/blob/master/install.sh). The systemd unit of this role follows the one it writes, under the licence of k3s that `meta/license.yml` names
- [Backup and restore of the cluster state](https://docs.k3s.io/datastore/backup-restore)
