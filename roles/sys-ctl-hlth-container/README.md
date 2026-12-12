# Docker Container Health Check

## Description

This role monitors the health status of Docker containers on the system. It detects containers that are either **unhealthy** or have **exited with a non-zero code**, and triggers alerts if issues are found.

## Overview

The role installs a health check script along with a `systemd` service and timer to run these checks at scheduled intervals.  
If unhealthy or failed containers are detected, the configured failure notifier (via `sys-ctl-alm-compose`) is triggered.

## Purpose

The primary purpose of this role is to ensure that Docker-based services remain operational. By automatically monitoring container health, it enables administrators to react quickly to failures, reducing downtime and preventing unnoticed service degradation.

## Features

- **Automated Health Checks:** Detects containers in `unhealthy` state or exited with non-zero exit codes.
- **Swarm Convergence:** On a swarm manager, a service short of its replicas counts as converged only when the newest task of each slot either completed, or is starting within seconds of a predecessor that completed with exit 0, as a one-off runner does after each job. A slot that starts for minutes, or after a failed task, is reported.
- **Systemd Integration:** Installs a one-shot service and timer to run health checks on a schedule.
- **Alerting Support:** Works with the [`sys-ctl-alm-compose`](../sys-ctl-alm-compose/README.md) role for failure notifications.
- **Redacted Log Excerpts:** The 200-line excerpt of a failed container passes through `files/python/redact.py` with the `LOG_REDACTION_RULES` of [22_logging.yml](../../group_vars/all/22_logging.yml), the same rules the log collector and the Loki ingest gateway apply.
- **Configurable Script Location:** Controlled via the `PATH_ADMINISTRATOR_SCRIPTS` variable.

## Further Resources

- [Docker Health Checks Documentation](https://docs.docker.com/engine/reference/run/#healthcheck)
- [Systemd Timers Documentation](https://www.freedesktop.org/software/systemd/man/systemd.timer.html)
