# Confluence

> **End of life.** Infinito.Nexus neither maintains nor tests this role, and the default `INFINITO_LIFECYCLES` envelope keeps it out of every CI round. Deploy it at your own risk and take support from [Atlassian Confluence](https://www.atlassian.com/software/confluence).

## Description

Confluence is Atlassian’s enterprise wiki and collaboration platform. This role deploys Confluence via Docker Compose, wires it to PostgreSQL, and integrates proxy awareness, optional OIDC SSO, health checks, and production-friendly defaults for Infinito.Nexus.

## Overview

The role builds a minimal custom image on top of the official Confluence image, prepares persistent volumes, and exposes the app behind your reverse proxy. Configuration is driven by variables (image, version, volumes, domains, OIDC). JVM heap sizing follows the container's `mem_limit`: `JVM_MAXIMUM_MEMORY` is 70 % of it and `JVM_MINIMUM_MEMORY` 35 %.

## Features

- **Fully Dockerized:** Compose stack with a dedicated data volume (`confluence_data`) and a slim overlay image for future add-ons.
- **Reverse-Proxy Ready:** Sets `ATL_PROXY_NAME/PORT/SCHEME/SECURE` so Confluence generates correct external URLs behind HTTPS.
- **OIDC SSO (Optional):** Pre-templated vars for issuer, client, scopes, JWKS; compatible with Atlassian DC SSO/OIDC marketplace apps.
- **Central Database:** PostgreSQL integration (local or central DB) with bootstrap credentials from role vars.
- **JVM Auto-Tuning:** `JVM_MINIMUM_MEMORY` / `JVM_MAXIMUM_MEMORY` are 35 % and 70 % of the service `mem_limit`.
- **Health Checks:** Curl-based container healthcheck for early failure detection.
- **CSP & Canonical Domains:** Hooks into platform CSP/SSL/domain management to keep policies strict and URLs stable.
- **Backup Friendly:** Data isolated under `{{ CONFLUENCE_HOME }}`.
- **No root under Kubernetes:** The pod runs as `2002:2002`, the user of the image, and gets its own copy of the folders the entrypoint writes its settings to. The downgrade guard asks the running pod for its version, because the pinned image cannot look at the volume before the update. Where the pod does not run, the deploy says that nothing was compared and goes on, and Confluence itself refuses to start on a home of a newer build. Kubernetes is not enabled for this role yet.

## Further Resources

- Product page: [Atlassian Confluence](https://www.atlassian.com/software/confluence)
- Docker Hub (official image): [atlassian/confluence](https://hub.docker.com/r/atlassian/confluence)

## Persona contract opt-outs

[`meta/services.yml`](./meta/services.yml) pins `sso.enabled` to `false` and [`tasks/main.yml`](./tasks/main.yml) provisions no Confluence account — account creation belongs to the licensed first-run setup wizard. Neither the `biber` nor the `administrator` persona has credentials to sign in with, so [`templates/playwright.env.j2`](./templates/playwright.env.j2) declares `PERSONA_BIBER_BLOCKED=true` and `PERSONA_ADMINISTRATOR_BLOCKED=true`. The `guest` persona and the baseline reachability assertions run unconditionally.
