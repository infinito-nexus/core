# LibreTranslate

This role serves **LibreTranslate** on a public domain as a front for [svc-ai-libretranslate-engine](../svc-ai-libretranslate-engine/README.md), the one role that runs a LibreTranslate container.
It is designed to integrate seamlessly into the Infinito.Nexus stack, including optional Redis and database backends, CSP handling, and analytics integration.

## Description

LibreTranslate is an open-source machine translation API that can be self-hosted.
This role adds what a browser and an MCP client need around the engine: a vhost, single sign-on, CSP handling, the corporate design, analytics and the MCP adapter. A small nginx forwarder in its own stack hands every request to the engine, so the vhost, the single sign-on sidecar and the MCP adapter reach the interface under the same name in compose and in swarm.

The role follows Infinito.Nexus conventions:

- container abstraction (`container`, `compose`)
- per-role meta configuration under `meta/services.yml` and `meta/server.yml`
- CSP-aware reverse proxy integration
- optional shared services (database, analytics)

## Overview

- Deployment via Docker Compose
- Stateless by default, with optional stateful backends
- Designed for reverse-proxy setups
- Suitable for internal services, public APIs, or desktop integration
- Compatible with the Infinito.Nexus role and metadata system

## Features

- Front for the LibreTranslate engine, which owns the image, the models, the GPU and the model store
- Optional Redis backend
- Optional database backend
- Optional Matomo analytics integration
- CSP configuration support
- Custom JavaScript injection
- Desktop integration toggle
- Health checks via HTTP
- **No root under Kubernetes:** The forwarder and its MCP adapter run as the users of their images; nginx writes only its process id and its request buffers. Kubernetes is not enabled for this role yet.
- Network and dependency handling via shared system roles

## Single sign-on

OIDC is wired in via a sidecar `web-app-keycloak`'s SSO-proxy sidecar that fronts the human-facing web UI only.
The programmatic API endpoints (`/translate`, `/detect`, …) MUST stay reachable with API-key auth even when the UI is gated, so the OIDC gate is restricted to the UI subpath; otherwise machine clients break.

LDAP is not feasible: LibreTranslate authenticates programmatic clients with API keys, and LDAP cannot map onto that model.
RBAC is also not feasible because authorisation in LibreTranslate is API-key-tier only and decoupled from any IDP.
The OIDC gate protects the UI but does not grant differential authorisation inside the app.
These LDAP and RBAC exceptions are documented per [lifecycle.md](../../docs/contributing/design/role/services/lifecycle.md).

## Configuration

All configuration is handled via `meta/services.yml` (services map at file root) and `meta/server.yml` (server block at file root).

Key sections include:

- `services.libretranslate`: the nginx forwarder ([templates/nginx.conf.j2](templates/nginx.conf.j2)) that the vhost, the single sign-on origin and the MCP adapter address
- `services.libretranslate-engine`: the engine this front forwards to; `load_only`, `directions`, `loading_model`, `model_store` and `gpu` are set on [svc-ai-libretranslate-engine](../svc-ai-libretranslate-engine/README.md), whose lazy path serves every selection the store's pins do not cover
- `services.redis`: enable Redis backend
- `services.matomo`: enable analytics
- `domains`: canonical and alias domains
- `csp`:

## Persona contract opt-outs

The sidecar oauth2-proxy admits only the LibreTranslate administrator RBAC group and whitelists just the machine API paths (`/translate`, `/detect`, …); see [`meta/services.yml`](./meta/services.yml). Inside the app, authorisation is API-key-tier only and decoupled from the IdP, as documented under [Single sign-on](#single-sign-on) above.
A non-admin visitor therefore has no UI session to drive, so [`templates/playwright.env.j2`](./templates/playwright.env.j2) declares `PERSONA_BIBER_BLOCKED=true`. The `administrator` and `guest` personas run unconditionally.

## Further Resources

- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/AsZHqKHUUjvrPuaHAyhe7X)
