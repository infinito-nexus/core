# Docker Compose

## Description

This Ansible role manages Docker Compose project structures and workflows for applications on Arch Linux. It creates dedicated instance directories, manages `.env` and `compose.yml` files, and provides automation logic for project reset, rebuild, and startup sequences.

Refer to the [Docker Compose documentation](https://docs.docker.com/compose/) and the [Arch Wiki – Docker](https://wiki.archlinux.org/title/Docker) for more details.

## Overview

This role creates a flexible directory layout for managing Docker Compose projects across environments. It ensures directories are initialized, optionally reset, and kept clean using internal flags like `RESET` or `CLEANUP`.

## Purpose

To offer a centralized, extensible system for managing containerized applications using Docker Compose within the Infinito.Nexus architecture. The role allows easy integration of services, secrets, configurations, and custom behaviors per application.

## Features

- **Dynamic Directory Structure:** Creates per-application instance folders for Compose setups.
- **Reset Logic:** Cleans previous Compose project files and data when `RESET` is enabled.
- **Handlers for Runtime Control:** Automatically builds, sets up, or restarts containers based on handlers. Notify `compose up` when rendered files or the service spec changed; notify `container recreate` when only in-container or in-database state changed and the process must reload it — the latter force-recreates in compose mode and forces a task recreation in swarm mode, where `docker stack deploy` alone would leave the running task untouched. To rebuild and recreate single services while the rest of the stack keeps running, set `compose_service_up_targets` to their service keys and notify `compose-service-up`; it acts in compose mode only and recreates a service only when its image or configuration changed. A role that stages a build input outside the rendered files notifies `compose-pending` with `compose-build` and `compose up`: it keeps the stack marked pending until `compose up` succeeds, so a run whose build failed resumes the build on the next deploy.
- **Decommission:** On a compose deploy without `--id` and with `CLEANUP`, the destructor stops every compose instance directly below `DIR_COMPOSITIONS` that no active role owns with `compose down --remove-orphans` and then deletes it, before `sys-service-terminator` starts the deferred services and the CLI tests run. The instance's named volumes stay; bind-mounted data inside the directory, such as `volumes/`, goes with it. A role counts as active when any host of the inventory carries it, when it is in the `CURRENT_PLAY_APPLICATIONS` dependency closure, or when the play prepared its instance. Only a directory named after a known role and carrying the full instance layout (`compose.yml`, `.env/`, `config/`, `services/`, `volumes/`) counts as an instance. An instance that a container outside its compose project is named after, such as a launcher-managed container, stays too. Every directory left alone is listed in the deploy output. The deploy fails before deleting anything when a container still carries the stopped project's name or working directory. A failure of the decommission, the deferred services, the CLI tests or a deferred service started in the background still unlocks the timers and fails the deploy.
- **Retired Units:** The weekly hard repair, which ran `compose down` and `up -d` on every instance, is gone. Each host that still carries its timer, service or script stops, disables and deletes them on its next deploy, before the destructor unlocks the timers again. `sys-ctl-rpr-container-soft` restarts a project with an unhealthy or exited container instead.
- **Repository Clone:** A role that passes `compose_repository_url` and `compose_repository_ref` gets a shallow clone of that ref in `compose_repository_path`. The role declares on its primary entity in `meta/services.yml` whether the ref is a `tag`, a `branch` or a `commit` as `ref_kind`, beside the `ref` or `source_version` it pins; the clone fetches `+refs/tags/<ref>:refs/tags/<ref>` for a tag, no extra refspec for a branch, and the commit itself for a commit, which must be a full 40-hex SHA. Check the kind with `git ls-remote <repository> <ref>`, never from the name.
- **Build Base Guard:** A role that also passes `compose_repository_dockerfiles` (service to Dockerfile path inside the clone) and `compose_repository_bases` (base entity to `FROM` reference) gets every listed Dockerfile read right after the clone, before any build, and the deploy fails on a `FROM` outside the declared bases, naming the offender. Stages a file names itself and `scratch` never offend. [svc-stack](../svc-stack/README.md) passes both from `services.stack.checkout.build`.
- **Template-ready Service Files:** Predefined service base and health check templates.
- **Integration Support:** Compatible with `sys-svc-proxy` and other Infinito.Nexus service roles.

## Diagnostics

`diagnose` ([files/shell/diagnose.sh](files/shell/diagnose.sh), installed as `BIN_DIAGNOSE` on every host that runs compose, with `diagnose.env` next to it from [templates/diagnose.env.j2](templates/diagnose.env.j2)) is the single entrypoint for diagnostics on a host; gates and operators call it instead of reading logs on their own.

- `diagnose service-logs <service>` prints the last `swarm_stack_stuck_log_lines` lines of a swarm service's task containers. It reads them from journald (`CONTAINER_NAME` of each task container), where every container logs, and falls back to `docker service logs` when this node's journal holds none of them, for example for a task on another node.

The swarm convergence gate [files/shell/swarm/stack_ready.sh](files/shell/swarm/stack_ready.sh) calls it for every stuck service, so the dump still prints inline in the deploy and CI log.
