# Docker Registry

## Description

Cluster-local [Docker Registry](https://distribution.github.io/distribution/)
that serves custom-built images to swarm workers.

## Overview

Runs as a manager-pinned stateful service (`service_is_stateful: true`) on the
swarm manager. Custom images built on the manager via `compose build` are
tagged and pushed to this registry; workers pull from it on `docker stack
deploy` and on reschedule, removing the need for out-of-band
`docker save | docker load` distribution.

Upstream images are mirrored here for the platforms the nodes of the swarm
have, nodes that are down included.
[registry_sync.py](../sys-svc-compose/files/python/swarm/registry_sync.py) asks
the manager for them on every deploy and compares them with what the mirrored
tag holds. A tag that holds them all causes no request to the upstream.

- **One platform in the swarm:** the stack host pulls, tags and pushes the
  image.
- **Several platforms:** `docker buildx imagetools create` copies the platforms
  of the nodes from registry to registry and leaves out the others. The stack
  host needs buildx 0.31.1 or newer: 0.29 to 0.31.0 also store the platforms
  they leave out, and older ones cannot choose platforms.
- **A node of another architecture joins:** the next deploy of a stack mirrors
  its images again, with the platform that was missing.
- **The upstream lacks one of the needed platforms:** the deploy goes on, and
  the log names image and platform. Keep such a service off the other nodes with
  a placement rule. Each deploy asks the upstream for this image again.
- **The upstream has none of the needed platforms:** a mirrored tag stays as it
  is, a missing one fails the deploy.
- **The upstream does not answer:** a mirrored tag stays as it is, a missing one
  fails the deploy.
- **Pinned by digest:** buildx copies the image with its complete upstream index
  in every swarm, because an index with fewer platforms has another digest.
- **Custom image:** it holds only the platform of the host that builds it.

In a swarm with several platforms, two of them take about twice the disk space
of one in this registry, and Docker Hub counts a pull for each copied platform.
Nothing collects old layers yet. Give the stack host of such a swarm a Docker
login or [svc-registry-cache](../svc-registry-cache/README.md) before a first
deploy with many images.

Storage lives in an NFS-backed volume so the registry contents survive
container restarts and manager reschedules.

## Features

- **Manager-pinned, stateful:** Single instance per cluster; bypasses swarm
  task lifecycle so its volume cannot end up on a worker.
- **NFS-backed storage:** `docker_registry_data` survives container/manager
  restarts when storage backend is NFS.
- **Insecure HTTP (v1):** No TLS for the initial implementation; the registry
  runs on the manager's host network and binds only the address the manager
  hostname resolves to, so no other interface listens. Each swarm node trusts
  the manager's `<host>:5000` via `daemon.json.insecure-registries`.
