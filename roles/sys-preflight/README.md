# Pre-flight

## Description

A pre-flight check probes a host before a deploy changes it and stops the deploy when the host is in a state the deploy cannot recover from on its own: a kernel without its modules, a full disk, a docker object that belongs to another project, a port a host service already holds, or a domain that does not resolve.

## Overview

This role runs the pre-flight checks of Infinito.Nexus. The constructor stage in `tasks/stages/01_constructor.yml` includes it on every host after the shared services are placed and before any package is installed.

The role runs while `VALIDATE` is true, which by default follows `DEBUG`; `--validate true` turns it on without debugging, `--validate false` on `infinito administration deploy dedicated` skips it together with the inventory validation. Each check has its own switch under `preflight.checks.<check>.enabled` in `meta/services.yml`, and every switch is on by default.

While `MIGRATE` is true (`--migrate`), the constructor first runs `tasks/migrate.yml`, whatever `VALIDATE` says. It stops the containers of every compose stack on a role network that left its subnet, moves the network to its subnet and starts the same containers again, so the deploy can still read the data of the old release through them (`tasks/networks/migrate.yml`). In swarm mode `files/python/swarm_services.py` keeps the services on the moved overlay networks in `SYS_PREFLIGHT_SWARM_STATE`, root-only on the manager because their specs hold secrets, and creates networks and services again; one-shot job services are left to the deploy. The swarm migration also gives every node a `docker_gwbridge` of the selected flavor. The network of a role outside the deploy moves too, unless a stack the deploy does not bring back uses it.

## Features

- **Kernel modules:** On a host outside a container, fails when the running kernel has no module index under `/usr/lib/modules` or `/lib/modules`, so Docker could not create its iptables chains after a restart (`kernel`).
- **Clock:** On a host outside a container, waits up to two minutes for chrony or timedatectl to report a synchronised clock (`clock`).
- **IP families:** In the standard flavor, fails when `NETWORK_IP_FAMILIES` names no known flavor, the host has no IPv6 default route, `NETWORK_ULA_PREFIX` is no valid ULA prefix, or `networks.internet.ip6` is not global (a nested host may use a ULA outside the prefix) or, on an edge host, not one of its own addresses (`families`).
- **Address plan:** Fails when two ranges of the address plan overlap: the role pool, the Docker and nested Docker address pools, the nested Docker bridge, `NETWORK_TOR_VIRTUAL_CIDR`, `NETWORK_MESH_POOL` and `NETWORK_ULA_PREFIX`. In swarm mode it also fails when the hosts set `NETWORK_ROLE_INDEX_POOL` or `NETWORK_ULA_PREFIX` differently (`plan`).
- **Disk space:** Fails when `/` or the Docker root directory is fuller than `SIZE_PERCENT_MAXIMUM_DISK_USAGE` and offers less than `SIZE_GB_MINIMUM_DISK_FREE`. Only on the second deploy of a full-cycle test round (`DEPLOY_IS_UPDATE`) with `STORAGE_CONSTRAINED`, a host below the free floor of `sys-svc-compose` first loses its ended containers, unused images, unused anonymous volumes and build cache, and the check measures again for up to ten minutes, since ZFS and btrfs hand freed blocks back late; any other deploy leaves them alone, since an ended container can hold files a role still has to rescue (`disk`).
- **Room for the tests:** With `STORAGE_CONSTRAINED` in a test runtime (`RUNTIME`), every swarm node below the same free floor loses the same data once more after the last role and before the tests in `tasks/stages/02_server.yml`, because an update leaves the images of the former release behind. A deploy that runs neither browser nor CLI tests skips it. It is no check and has no switch.
- **Docker networks:** Fails when a network named after an entity holds a subnet outside the block its role declares, carries the compose label of another project, or occupies a subnet another role declares. A network without a compose label, or labelled with a declaring role id, passes on its subnet. A local network named after its entity that drifted off its declared block, for example after an upgrade re-addressed the role, is re-addressed after every check passed: the containers of its compose project are stopped with ten minutes of grace and removed with the network, so the deploy recreates both on the declared subnet. The same happens to a local network an older release created under the compose project its role names in `networks.local.former_project`. A deploy limited to other applications does not re-address it but fails; a container of another compose project, one without labels or a swarm task on it still fails the check, and so does a drifted swarm network, whose stack `docker stack rm <entity>` removes with it. A network that lacks the IPv6 block of the standard flavor, or keeps one in the legacy flavor, counts as drifted too. A deploy with `--migrate` moves every drifted network before the checks, in swarm mode as well and with containers of other projects on it (`networks`).
- **Docker containers:** Fails when a container a role declares carries no compose or stack label naming its entity (`containers`).
- **Docker volumes:** Fails when a volume a role declares is labelled with another project. A volume without any label, or labelled with a declaring role id, passes (`volumes`).
- **Address pools:** Fails when a `default-address-pools` entry in `/etc/docker/daemon.json` overlaps a role subnet, `NETWORK_MESH_POOL` or `NETWORK_TOR_VIRTUAL_CIDR` (`pools`).
- **Public ports:** Fails when a host process outside Docker listens on a public port the deploy binds (`ports`).
- **Clearnet domains:** Fails when a clearnet domain the deploy serves on the host does not resolve through `getent hosts` (`domains`).
- **Managed settings:** Fails when a value of a managed form of a deployed role names nothing in the inventory or still holds template text (`forms`). It names every such form at once, before any application is changed.
- **Inventory validation:** The deploy CLI validates the inventory before Ansible starts unless `--validate false` is given or `inventory` is switched off (`inventory`).

## Usage

Switch a check off for one host in its inventory:

```yaml
applications:
  sys-preflight:
    services:
      preflight:
        checks:
          ports:
            enabled: false
```

The deploy CLI reads the `inventory` switch from this role's `meta/services.yml` before Ansible starts, so an inventory override does not reach it; edit `meta/services.yml` to switch the inventory validation off.
