# Customer cluster

## Description

[Kubernetes](https://kubernetes.io/) runs apps on several servers and moves them to a healthy server when one of them fails. Many companies already run a cluster of their own.

## Overview

This role connects a deploy to a cluster that already exists. It uses only the API of the cluster. It installs nothing on the servers. Besides the apps, only the deploy account with its rights and the two namespaces `infinito-check` and `infinito-deploy` stay in the cluster.

The group `svc-k8s-api` holds one host, the one that deploys. A cluster that Infinito.Nexus sets up itself belongs to [svc-k3s-member](../svc-k3s-member/) instead. One inventory uses one of the two.

## Features

- **Check first:** One run names everything it can see that the cluster lacks, before the deploy changes anything in the cluster.
- **Small account:** The deploy account works in the namespaces of its apps and in the one of the check. In the whole cluster it only reads the storage classes. It cannot create a namespace, read the Secrets of the cluster or reach a server. It holds no right in its own namespace, because with a Secret there it could turn a token that ends into one that does not.
- **Matching kubectl:** The role installs `kubectl` in the version of the cluster. It finds the access file by itself, so `container exec` and `container logs` reach the pods too.
- **No root:** Every app runs without root. An app with a written exception stays out of a customer's cluster, because its policy would count for the whole cluster.
- **Fixed images:** An image that a role builds goes to the registry you name. The cluster runs exactly the content the registry confirmed.

## Requirements

The guide [Deploy to a customer's cluster](../../docs/administration/kubernetes.md) lists what the cluster must provide. It also shows how to create the account, how to deploy and how to remove everything.

The inventory can name the namespaces of the deploy as `services.k8s-api.namespaces`. Leave the list empty to take every app the inventory runs on Kubernetes, with the apps those need.

## Further Resources

- [Kubernetes documentation](https://kubernetes.io/docs/home/)
- [Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
