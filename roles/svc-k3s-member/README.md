# k3s

## Description

[k3s](https://k3s.io/) is a complete, certified Kubernetes in one program. Kubernetes runs apps on several servers and moves them to a healthy server when one of them fails.

## Overview

This role turns the hosts of the group `svc-k3s-member` into one Kubernetes cluster. As soon as that group has a host, every app of the inventory is deployed to Kubernetes instead of Compose or Swarm.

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

- **Pinned release:** The program is downloaded in one fixed version and refused when its checksum does not match.
- **Safe founding:** The first control server founds the cluster only when no other control server already holds one. If one of them does not answer, the run stops instead of founding a second cluster beside the first.
- **Two secrets:** A node that only runs apps gets a secret that cannot admit a control server.
- **Encrypted at rest:** Passwords and keys are encrypted in the state of the cluster. The run fails when they are not.
- **Encrypted in transit:** Traffic between apps on different servers runs through WireGuard. The run fails when it does not.
- **Closed ports:** The internal ports of the cluster accept only its own servers.
- **Shared images:** An image that a role builds is handed to one server, and the others fetch it from there. No registry has to run, and the image stays available when a server is lost.
- **Reachable on every server:** Each server answers on ports 80 and 443, so the websites stay reachable when one of them is lost. List the addresses of all servers in the DNS records.
- **Bounded processes:** No pod can start more than `KUBERNETES_POD_PIDS_LIMIT` processes, and each server keeps some process numbers for itself, so a runaway app cannot take it down.
- **One at a time:** A new release or configuration restarts one server after the other, each only when the one before is ready again. The run stops at the first one that does not come back, so the majority stays up.

## Requirements

- Each control server needs 2 CPUs and 2 GB of memory for k3s itself, plus what the apps need.
- The clock of all servers must agree, and they must reach each other on TCP 2379, 2380, 5001, 6443 and 10250 and on UDP 51820.
- No host of the cluster may be in the group `svc-net-wireguard`, because both need the UDP ports 51820 and 51821.
- Set `k3s_node_ip` for a host whose default route does not lead to the other servers. It must be the first IPv4 address of its interface.
- Set `k3s_public_ip` for a host that visitors reach on another address than the one of its default route. On an address the cluster does not know, the apps see a pod instead of the visitor, and rules that allow only certain addresses fail. The address must be on an interface of the host. Behind a router that translates addresses, that is the one on this side of the router.
- Set `networks.internet.dns` when the apps should ask your own name server. Otherwise they ask `NETWORK_PUBLIC_DNS_RESOLVERS`.

## Operations

The administrator of the cluster works on a control server, where `kubectl` needs no further setup:

```bash
kubectl get nodes
kubectl get pods --all-namespaces
```

A pod leaves a lost server after `KUBERNETES_NODE_LOSS_SECONDS`. A changed value reaches the apps with their next deploy. The pods of the cluster itself, the name service among them, keep the old one until they are created anew with `kubectl --namespace kube-system rollout restart deployment`.

A control server that is lost for good is removed with `kubectl delete node <name>` on one of the others. Install the replacement under the same or a new name, list it in both groups and run the deploy again. It then joins the existing cluster.

## Further Resources

- [k3s documentation](https://docs.k3s.io/)
- [Backup and restore of the cluster state](https://docs.k3s.io/datastore/backup-restore)
