# Elasticsearch

## Description

This Ansible role deploys and configures a central Elasticsearch search engine in a Docker container using Docker Compose. It is designed to simplify search administration by automating the creation of networks, containers, and per-consumer index namespaces (a role and user scoped to `<entity>-*` indices) for a secure and high-performance environment.

## Overview

Built for environments that demand reliability and ease of management, this role:

- Sets up a dedicated Docker network for Elasticsearch.
- Deploys a single-node Elasticsearch container with minimal security and automated healthchecks.
- Automates per-consumer provisioning (index-scoped role, user, and namespace) to streamline your workflows.

## Purpose

The purpose of this role is to provide an effortless way to deploy a central Elasticsearch engine via Docker so that application roles stay stateless, unpinned and NFS-shareable in swarm while the engine keeps its on-disk index state node-local. See [docs/architecture/central-engines.md](../../docs/architecture/central-engines.md).

## Features

- **Automated Deployment:** Installs Elasticsearch with minimal manual steps.
- **Per-Consumer Isolation:** Each consumer gets a role and user scoped to its own `<entity>-*` index namespace.
- **Enhanced Security:** The service is bound to `127.0.0.1:9200`, restricting access and enhancing security.
- **Seamless Docker Integration:** Works harmoniously with Docker Compose and other roles in your infrastructure.
- **Memory-map floor:** hands `vm.max_map_count: 262144` (`ELASTICSEARCH_SYSCTL_PARAMETERS`) to [sys-sysctl](../sys-sysctl/), which persists it in `/etc/sysctl.d/99-elasticsearch.conf`; the key is host-global, so it is skipped inside a container.
- **Memory lock:** `bootstrap.memory_lock=true` keeps the heap out of swap, and the unlimited `memlock` in [compose.yml.j2](./templates/compose.yml.j2) lets it work, as [Elastic asks for in Docker](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/install-elasticsearch-docker-prod). With the default of 8 MiB the lock fails, while the node still starts and reports green. The lock is needed, because [svc-opt-swapfile](../svc-opt-swapfile/) gives hosts swap and a Swarm stack file cannot turn swap off for one service. `GET _nodes?filter_path=**.mlockall` shows whether the lock holds.
