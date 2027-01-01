# CloudNativePG

## Description

[CloudNativePG](https://cloudnative-pg.io/) is an operator for [Kubernetes](https://kubernetes.io/). An operator is a program inside the cluster that looks after one kind of software. This one runs PostgreSQL on several servers. It starts the instances, keeps the copies up to date and picks a new writer when a server dies.

## Overview

This role installs the operator with its kinds, its rights and its network rules. It holds no database. [svc-db-postgres](../svc-db-postgres/) describes the database cluster and pulls this role in by itself, so an inventory does not name it.

The operator runs twice, on two servers. One copy works, the other takes over when the first one is gone.

## Features

- **Fixed release:** The role loads the manifest of one release and checks its checksum. The image has the same version.
- **Small rights:** The release would let the operator read every Secret of the cluster. Here it works in the namespaces of the databases it serves and in its own.
- **Closed network:** The operator reaches the name service, the API of the cluster and the status port of the instances. No other port than its webhook can be reached.
- **No root:** The pods run under the Pod Security level `restricted`.

## Requirements

The role runs on the cluster that [svc-k3s-member](../svc-k3s-member/) sets up. It refuses the cluster of a customer, because the kinds and the webhooks of the operator count for the whole cluster, and the deploy account may not create them there.

`services.cloudnativepg.engines` lists the roles whose databases the operator serves.

## Further Resources

- [CloudNativePG documentation](https://cloudnative-pg.io/documentation/current/)
