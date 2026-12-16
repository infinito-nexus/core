# Cleanup Docker Resources

## Description

This role performs a complete cleanup of Docker resources by invoking a systemd-managed script.
It removes unused Docker images, stopped containers outside compose projects, networks, build cache, and anonymous volumes.
The cleanup is fully automated and can run on a schedule or be triggered manually.

## Overview

Optimized for maintaining a clean and efficient Docker environment, this role:

- Loads and triggers the anonymous volume cleanup role.
- Installs a systemd service and timer for Docker pruning.
- Deploys a cleanup script that invokes:

  - The anonymous volume cleanup service.
  - `container container prune` for stopped containers that belong to no compose project, and `container network prune`.
  - `container image prune -a` and `container builder prune -a` while a filesystem exceeds `SIZE_PERCENT_CLEANUP_DISC_SPACE`, otherwise only their dangling parts.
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
- **Compose Containers Survive:** A stopped container of a compose project stays, together with its image: a database that crashed because the disk filled up must come back with `compose up`, not vanish with the prune that frees the space. Only stopped containers without the `com.docker.compose.project` label are pruned.
- **Size-Gated Image Prune:** Removes every unused image and the build cache only while a filesystem exceeds `SIZE_PERCENT_CLEANUP_DISC_SPACE`; below it, only dangling images and dangling build cache go.
- **Systemd Integration:** Registers a systemd unit and timer for automated cleanup.
- **Scheduled Execution:** Runs daily (or as configured) based on `SYS_SCHEDULE_CLEANUP_DOCKER`.
- **Force Execution Mode:** When `CLEANUP=true`, cleanup is executed immediately.
- **Safe Execution:** Includes validation for missing services and Docker availability.

## Script Behavior

The cleanup script:

1. Checks whether the anonymous volume cleanup service is defined and available.
2. Starts the service if present.
3. Prunes stopped containers outside compose projects and unused networks.
4. Prunes every unused image and the build cache when a filesystem exceeds `SIZE_PERCENT_CLEANUP_DISC_SPACE`, otherwise only their dangling parts.
5. Stops execution immediately on errors (`set -e` behavior).
