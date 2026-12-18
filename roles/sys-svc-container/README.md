# Docker Server

## Description

This role installs and maintains the Docker service, including Docker Compose, on Linux systems.  
It is part of the [Infinito.Nexus Project](https://s.infinito.nexus/code), maintained and developed by [Kevin Veen-Birkenbach](https://www.veen.world/).

## Overview

The role ensures that Docker and Docker Compose are present, integrates essential backup, repair, and health check roles, and supports cleanup or full reset modes for a fresh Docker environment.  
When enabled via `MODE_CLEANUP` or `MODE_RESET`, it will automatically prune unused Docker resources.  
`MODE_RESET` additionally restarts the Docker service after cleanup.

## Features

- **Automated Installation**  
  Installs Docker and Docker Compose via the system package manager.

- **Integrated Dependencies**  
  Includes backup, repair, and health check sub-roles
  
- **Cleanup & Reset Modes**  
  - `MODE_CLEANUP`: Removes unused Docker containers, networks, images, and volumes.  
  - `MODE_RESET`: Performs cleanup and restarts the Docker service.

- **Handler Integration**  
  Restart handler ensures the Docker daemon is reloaded when necessary.

- **Image Pre-Pull**  
  [start.yml](tasks/utils/prepull/start.yml) pulls the images the deploy of the host runs, as listed by the `update_pull_images` filter, that the host does not hold yet under the pinned reference ([pull.yml](tasks/utils/prepull/pull.yml)), three at a time in a background job right before the shared services load; with nothing missing no job starts.
  It runs whatever `ASYNC_ENABLED` says, when `STORAGE_CONSTRAINED` and `MODE_RESET` are false and the host is a stack host, so never on a swarm worker.
  [reap.yml](tasks/utils/prepull/reap.yml) collects the job before the E2E run, or at the start of the destructor on a host without a server stage, and prints the pulls that failed.
  A failed pull or the time limit of `SYS_SVC_CONTAINER_PREPULL_ASYNC_TIME` does not fail the deploy, and each app still pulls its images itself.

## Daemon config

[daemon_config.yml](tasks/daemon_config.yml) writes `/etc/docker/daemon.json` on every host this role manages: on Docker in Docker hosts through [02_docker_in_docker.yml](tasks/02_docker_in_docker.yml), on bare hosts from [00_core.yml](tasks/00_core.yml), and once more from `svc-virt-kata` after it installed its runtimes. It renders [daemon.json.j2](templates/daemon.json.j2) and merges the result into the file already on the host:

- The keys in `SYS_SVC_CONTAINER_DAEMON_MANAGED_KEYS` ([vars/main.yml](vars/main.yml)) belong to the role. The render sets them, a managed key the render leaves out is removed, and a value set by hand does not survive.
- Every other key stays, for example `live-restore`. On a bare host that includes `storage-driver`, `mtu` and `firewall-backend`, which the render sets only on Docker in Docker hosts, and `data-root`, which it carries.
- `firewall-backend` stays out of bare hosts because a live switch to `nftables` keeps Docker's iptables `FORWARD` policy `DROP` until a reboot, and after the reboot dockerd does not start, since nothing makes IPv4 forwarding persistent.
- The file is written only when the parsed result differs, so a deploy without changes leaves dockerd alone.

Before it writes, the role reads the `ExecStart` of `docker.service` and stops the deploy when a flag there sets a key the render writes, because dockerd refuses to start with a key set both as a flag and in the file. A changed file restarts dockerd, and with it every container on the host unless `live-restore` is on.

## Resource limits

[resource.yml.j2](templates/resource.yml.j2) renders the compose `cpus`, `mem_reservation`, `mem_limit` and `pids_limit` of every service, and [deploy.yml.j2](templates/deploy.yml.j2) renders the swarm equivalents. Each value comes from `services.<service>.<key>` of the role's `meta/services.yml`, overridable per host in the inventory, and falls back to the fair share `lookup('resource', …)` computes from the host.

`cpus` also takes a percentage, which is read against `RESOURCE_HOST_CPUS`: the host's raw core count, without the two-CPU host reserve and without the division by running containers that the fair-share default applies. `100%` is the whole machine, `50%` is half of it:

```yaml
applications:
  web-app-docs:
    services:
      docs:
        cpus: 50%
```

A percentage is the only portable way to size against the machine. Docker refuses a `cpus` above the host's core count (`range of CPUs is from 0.01 to N.00`), so `cpus: "4"` is a hard failure on a two-core host while `50%` is valid everywhere. `100%` resolves to exactly that ceiling and can never be rejected.

Shares are rounded to `0.01`, Docker's granularity, and never fall below it. A percentage above 100 is refused, and so is a bare `cpus: 0` — Docker reads a zero as *uncapped* rather than as none, so it has to be written as `100%` to mean the machine.

A role that needs the number itself, to size a worker pool or a thread count, reads it with [`lookup('cpus', application_id, '<service>')`](../../plugins/lookup/cpus.py). Reaching for `services.<service>.cpus` through `lookup('config', …)` returns the raw text and would size that pool from the string `95%`.

Two limits:

- It caps, it does not reserve. Handing one container every CPU removes the backpressure that keeps it from crowding out a parallel deploy, and nothing stops several services from each claiming `100%`.
- The resource budget the `ressources` CLI and the variant lint compute parses `cpus` as a plain float, so a service written as a percentage contributes nothing to that total.

## Swarm update order

[deploy.yml.j2](templates/deploy.yml.j2) reads `services.<service>.update_order` of the role's `meta/services.yml` the same way and renders it as `deploy.update_config.order`. Without the key no `order` is rendered and Swarm applies its own `stop-first` default. Set `update_order: stop-first` on a service whose old and new task must never run side by side, for example one that owns a node-local store or keeps state that a second process would split:

```yaml
openbao:
  update_order: stop-first
```

## Logging contract

Every container logs to journald, the one log store every reader of the host shares (Wazuh, the journal health check, a future full-log collector):

- **Compose services** take their logging from `{{ lookup('container_logging') | indent(4) }}` ([plugins/lookup/container_logging.py](../../plugins/lookup/container_logging.py)), which [templates/base.yml.j2](templates/base.yml.j2) and the shared service templates include. The journald tag is the role's `application_id`, and the container carries the label `DOCKER_LOG_LABEL=<application_id>`, which the driver's `labels` option copies into every journal entry. A service of a shared provider, such as a role's Redis or MariaDB sidecar, carries the consuming role's `application_id`. The integration test `test_no_role_writes_its_own_logging_block` in [test_compose_templates.py](../../tests/integration/infrastructure/docker/test_compose_templates.py) fails a template that writes its own `logging:` block.
- **Every other container** follows the daemon's default in [templates/daemon.json.j2](templates/daemon.json.j2): `log-driver` `journald` with the container name as tag and the same `labels` option (`lookup('container_logging', 'daemon')`).

Nested Docker daemons inside a container (Matrix's bridge daemon) keep their own `json-file` default, because a container has no journald.

## Docker's log rate limit

Every container's log line belongs to `docker.service`, so all containers share one journald rate limit; at journald's default that is 10000 lines per 30 s, about 333 lines/s for the whole host. A drop-in `/etc/systemd/system/docker.service.d/log-rate-limit.conf` gives `docker.service` its own `LogRateLimitIntervalSec` and `LogRateLimitBurst`, `services.svc-container.log_rate_limit` in [meta/services.yml](meta/services.yml): 30 s and 50000 lines (about 1,667 lines/s), an engineering value to be re-measured during rollout. systemd needs version 240 or later for it, which the current releases of all five distributions have.

systemd hands this limit to journald only when `docker.service` starts, and restarting Docker restarts every container, so the role never restarts Docker. It writes the drop-in before the Docker package is installed, so on a fresh host the limit is active from Docker's first start. On an existing host it becomes active at the next Docker restart or reboot; until then every deploy prints a warning with the active and the configured value. The active value is what systemd exported for the running unit in `/run/systemd/units/log-rate-limit-{interval,burst}:docker.service` ([files/python/active_rate_limit.py](files/python/active_rate_limit.py)).

**Risk: shared budget.** One noisy or compromised container can use up `docker.service`'s budget and get other apps' lines suppressed in the same interval, which can hide an attack (log-flood evasion). journald logs every suppression as `Suppressed N messages from <unit>`; the Wazuh agent forwards exactly those lines (root-only, from journald's own driver transport) and rule `100140` alerts on them at level 7.

## GPU

[00_core.yml](tasks/00_core.yml) stats `/dev/nvidia0` and `SYS_SVC_CONTAINER_GPU_DRIVER` (`/usr/bin/nvidia-smi`). A host counts as a GPU host only when both exist: then [gpu.yml](tasks/00_core/gpu.yml) installs the container toolkit and publishes the devices, and [`lookup('gpu', …)`](../../plugins/lookup/gpu.py) hands them to every service that declares `gpu: true`.

| Device node | Driver | Host | Result |
| --- | --- | --- | --- |
| yes | yes | any | GPU host |
| no | any | any | CPU host |
| yes | no | container | CPU host: a privileged container, such as a swarm lab node, sees the host's device node without its driver |
| yes | no | bare | the deploy stops: install the driver utilities, or unload the `nvidia` kernel module to run on the CPU |

## License

This role is released under the Infinito.Nexus Community License (Non-Commercial) (CNCL).  
See [license details](https://s.infinito.nexus/license).
