# k3s control server

## Description

[k3s](https://k3s.io/) is a complete, certified Kubernetes in one program. Its control servers store the state of the cluster and decide which app runs on which server.

## Overview

This role is a group name and carries no tasks. A host in the group `svc-k3s-server` becomes a control server of the cluster that the role [svc-k3s-member](../svc-k3s-member/) sets up, so it must be listed in both groups.

The group holds 1 host, or an odd number of at least 3, because every change of the cluster needs a majority of its control servers. The first host of the group is the one every deploy talks to.

## Features

- **Marker role:** Selects which hosts of `svc-k3s-member` run the control part of k3s.

## Further Resources

- [High availability with embedded etcd](https://docs.k3s.io/datastore/ha-embedded)
