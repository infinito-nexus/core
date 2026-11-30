# n8n

## Description

[n8n](https://n8n.io/) is an open-source workflow automation platform. Connect services, transform data, and build integrations using a visual low-code editor or custom JavaScript/Python nodes.

## Overview

This role deploys n8n Community Edition using the upstream `docker.n8n.io/n8nio/n8n` image backed by a PostgreSQL database (consumed from the central `svc-db-postgres` via [svc-stack](../svc-stack/README.md)). Authentication is handled by an **oauth2-proxy** sidecar (Keycloak OIDC) in V1, or left to n8n's own user-management UI in V2. n8n Community Edition does not support LDAP — it is gated behind n8n's Enterprise license (`ldap.controller.ee.js` is not registered in CE) — so no LDAP variant is offered. Credentials stored inside n8n are encrypted at rest with a stable `N8N_ENCRYPTION_KEY`.

## Features

- **Visual workflow editor:** Drag-and-drop canvas with 400+ built-in integrations.
- **Webhook triggers:** Expose workflow endpoints for external systems to call.
- **SSO via oauth2-proxy with auto-provisioning:** V1 gates all access through the shared Keycloak OIDC client (oauth2-proxy edge). openresty forwards the authenticated identity to n8n as a trusted `Remote-Email` header (`templates/proxy.conf.j2`); an `EXTERNAL_HOOK_FILES` script (`files/hooks.js`, adapted from [PavelSozonov/n8n-community-sso](https://github.com/PavelSozonov/n8n-community-sso)) reads that header, auto-provisions a local n8n user on first sign-in, and issues n8n's own session cookie, so an admitted user lands directly in the workflow editor, with no second, n8n-local login step.
- **Restricted access:** `sso.oauth2.allowed_groups` in `meta/services.yml` admits only members of the `web-app-n8n` `administrator` and `mcp` RBAC groups. Every other Keycloak user, biber included, is refused by oauth2-proxy with a 403. n8n Community Edition offers no group-to-role mapping, so every admitted user except the owner (`users.administrator.email`) is provisioned as `global:member`.
- **Encrypted credential storage:** `N8N_ENCRYPTION_KEY` protects all saved credentials at rest; the key is stable across re-deploys.
- **Postgres backend:** Workflow definitions, execution history, and user data persist in the central `svc-db-postgres`.

## Variant Matrix

| | V1 (sso) | V2 (no auth) |
|---|---|---|
| oauth2-proxy SSO | ✓ | ✗ |
| Shared postgres | ✓ | ✗ |

## First-Run Setup

The deployment bootstrap (`tasks/01_bootstrap.yml`) automatically creates the owner account on first run using the platform-generated `owner_password` credential. No manual wizard step is required.

**V1 (SSO):** The oauth2-proxy edge gate redirects all requests to Keycloak and admits only members of the `web-app-n8n` `administrator` and `mcp` groups. `files/hooks.js` reads the trusted `Remote-Email` header openresty sets once the gate passes and auto-provisions/logs in the matching n8n user (role `global:member`, or the pre-existing owner for `users.administrator.email`), so an admitted user lands directly on n8n's own workflow surface with no second, n8n-local login step. To admit a user, add them to the `administrator` or `mcp` role group of `web-app-n8n` in Keycloak.

**V2 (no auth):** n8n presents its native login UI. The administrator logs in with the email configured in `users.administrator.email` and the password stored in the platform credential `credentials.owner_password`. Retrieve it with:

```
ansible-vault view group_vars/web-app-n8n.yml
```

## Sellbird CRM Bridge

`services.sellbird_bridge.enabled: true` imports the workflows `files/workflows/sellbird-espocrm.json` and `files/workflows/sellbird-suitecrm.json`, each only when its CRM role is deployed. They take the signed webhooks of [dsk-sellbird](../dsk-sellbird/README.md) on `/webhook/sellbird/events/<crm>`, verify the `Sellbird-Signature` HMAC within a 300 s window, drop repeated `Sellbird-Delivery` ids, answer 429 above `rate_limit` events per user and minute, and write Leads, Notes and Meetings tagged `source=sellbird` through a restricted API user of the CRM. `GET /webhook/sellbird/optout/<crm>` returns the CRM's opted-out addresses and domains to a caller with the user's bearer. `wireguard_only: true` limits both paths to the WireGuard subnet.

Every bridge user is an entry under `services.sellbird_bridge.users` with a `generation` and the CRM user id per CRM (`crm_users.espocrm`, `crm_users.suitecrm`). The webhook secret and the bearer of each user derive from the generated `sellbird_bridge_seed`. Print them with `python3 files/python/provision/sellbird.py credentials --user <name> --generation <n>`, feeding the seed on stdin, and copy both into the workstation inventory as the `webhook_secret` and `bridge_bearer` credentials of `dsk-sellbird`. Raising `generation` rotates one user. The Playwright spec signs as the separate test identity `infinito-e2e`, whose own generated `sellbird_e2e_webhook_secret` and `sellbird_e2e_bridge_bearer` are the only bridge credentials its env carries; map it to a CRM test user under `e2e_crm_users` to run the spec.

The managed MCP server also serves the read-only tools `sellbird_list_leads`, `sellbird_list_replies` and `sellbird_list_meetings` over the records tagged `source=sellbird`, with a bounded page size. Without a bridged CRM they answer an empty list.

## Developer Notes

Variant matrix: [variants.yml](./meta/variants.yml). Service flags and image pin: [services.yml](./meta/services.yml). Credentials declared in [secrets.yml](./meta/secrets.yml).

## Further Resources

- [n8n Official Website](https://n8n.io/)
- [n8n Docker Documentation](https://docs.n8n.io/hosting/installation/docker/)
- [n8n GitHub](https://github.com/n8n-io/n8n)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/1AL9uwstN6zyfFSu5FRHah)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/6L8SmCb7o4fd6pxP34uRsq)
