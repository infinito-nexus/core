# Docker Healer

## Description

This Ansible role automatically restarts Docker Compose configurations with exited or unhealthy containers on Arch Linux systems. It ensures the stability of containerized workloads by recovering from common error conditions like port binding issues.  

## Overview

Tailored for Arch Linux, this role monitors containers for failure states and initiates a controlled restart of affected Compose configurations. If port conflicts prevent recovery on a node outside a swarm, the role stops the affected stack, restarts Docker, and recreates the container environment.

## Purpose

The purpose of this role is to provide automated healing for Docker Compose environments, minimizing manual recovery effort and reducing downtime.

## Features

- **Container Health Monitoring:** Detects unhealthy or exited containers.
- **Automated Recovery:** Restarts failed containers and resolves port binding issues.
- **Own Stacks Only:** Restarts only projects below `DIR_COMPOSITIONS`. A stack started from anywhere else, such as one of a CI job, is left alone; the container health check still reports it.
- **Swarm Nodes:** Repairs those of these projects that run beside the swarm, such as those of roles with `compose_mode_force: compose`; the swarm replaces its own tasks. The role tells them apart by the label `com.docker.compose.project.working_dir`, which Compose sets when it starts a container. The project label is also part of every image Compose built, so swarm tasks carry it too. A port conflict there leaves the project as it is and fails the unit, because a restart of Docker would stop every task on the node.
- **Run-once Setup Logic:** Ensures idempotent execution by controlling task flow with internal flags.
- **System Role Integration:** Seamlessly integrates with Infinito.Nexus system maintenance logic.
