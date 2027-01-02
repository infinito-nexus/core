# Cleanup Docker Resources

## Description

This role performs a complete cleanup of Docker resources by invoking a systemd-managed script.
It removes unused Docker images, stopped containers, networks, build cache, and anonymous volumes.
The cleanup is fully automated and can run on a schedule or be triggered manually.

## Overview

Optimized for maintaining a clean and efficient Docker environment, this role:

- Loads and triggers the anonymous volume cleanup role.
- Installs a systemd service and timer for Docker pruning.
- Deploys a cleanup script that invokes:

  - The anonymous volume cleanup service.
  - `container system prune -a -f` while a filesystem that holds images exceeds `SIZE_PERCENT_CLEANUP_DISC_SPACE`, otherwise `container system prune -f`.
- Allows forced execution during maintenance runs (`CLEANUP`).

## Purpose

The primary purpose of this role is to prevent storage bloat caused by unused Docker images, volumes, and build artifacts.
Regular pruning ensures:

- Reduced disk usage
- Improved system performance
- Faster CI/CD and container deployments
- More predictable Docker engine behavior

## Features

- **Anonymous Volume Cleanup:** Integrates with `sys-ctl-cln-anon-volumes` to remove stale volumes.
- **Size-Gated Docker Prune:** Removes every unused image and the build cache with `container system prune -a -f` only while a filesystem that holds images exceeds `SIZE_PERCENT_CLEANUP_DISC_SPACE`; below it, `container system prune -f` removes stopped containers, unused networks, dangling images and dangling build cache. That is the filesystem of the Docker data root and, where Docker keeps its images in the image store of containerd, also the one of `services.docker.containerd_root`.
- **Lock:** Waits until no backup, repair or storage move runs, because those keep containers stopped and a prune deletes stopped containers.
- **Systemd Integration:** Registers a systemd unit and timer for automated cleanup.
- **Scheduled Execution:** Runs daily (or as configured) based on `SYS_SCHEDULE_CLEANUP_DOCKER`.
- **Force Execution Mode:** When `CLEANUP=true`, cleanup is executed immediately.
- **Safe Execution:** Includes validation for missing services and Docker availability.

## Script Behavior

The cleanup script:

1. Checks whether the anonymous volume cleanup service is defined and available.
2. Starts the service if present.
3. Runs `container system prune -a -f` when a filesystem that holds images exceeds `SIZE_PERCENT_CLEANUP_DISC_SPACE`, otherwise `container system prune -f`.
4. Stops execution immediately on errors (`set -e` behavior).
