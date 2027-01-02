# n8n

## Description

[n8n](https://n8n.io/) is an open-source workflow automation platform. Connect services, transform data, and build integrations using a visual low-code editor or custom JavaScript/Python nodes.

## Overview

This role deploys n8n Community Edition using the upstream `docker.n8n.io/n8nio/n8n` image backed by a PostgreSQL database (consumed from the central `svc-db-postgres` via [svc-stack](../svc-stack/README.md)). Authentication is handled by an **oauth2-proxy** sidecar (Keycloak OIDC) in V1, or left to n8n's own user-management UI in V2. n8n Community Edition does not support LDAP — it is gated behind n8n's Enterprise license (`ldap.controller.ee.js` is not registered in CE) — so no LDAP variant is offered. Credentials stored inside n8n are encrypted at rest with a stable `N8N_ENCRYPTION_KEY`.

## Features

- **Visual workflow editor:** Drag-and-drop canvas with 400+ built-in integrations.
- **Webhook triggers:** Expose workflow endpoints for external systems to call.
- **SSO via oauth2-proxy with auto-provisioning:** V1 gates all access through the shared Keycloak OIDC client (oauth2-proxy edge). openresty forwards the authenticated identity to n8n as a trusted `Remote-Email` header (`templates/proxy.conf.j2`); an `EXTERNAL_HOOK_FILES` script (`files/hooks.js`, adapted from [PavelSozonov/n8n-community-sso](https://github.com/PavelSozonov/n8n-community-sso)) reads that header, auto-provisions a local n8n user on first sign-in, and issues n8n's own session cookie, so an admitted user lands directly in the workflow editor, with no second, n8n-local login step.
- **Identity headers bound to the front proxy:** openresty sends the `sso_proxy_secret` credential as `X-Infinito-Sso-Proxy` beside the identity headers. The hook takes the credential and the identity headers out of every request, so a workflow sees neither. It hands the identity to the sign-in when the credential is right; any other request sees n8n's own login form.
- **Restricted access:** `sso.oauth2.allowed_groups` in `meta/services.yml` admits only members of the `web-app-n8n` `administrator` and `mcp` RBAC groups. Every other Keycloak user, biber included, is refused by oauth2-proxy with a 403. n8n Community Edition offers no group-to-role mapping, so every admitted user except the owner (`users.administrator.email`) is provisioned as `global:member`.
- **Encrypted credential storage:** `N8N_ENCRYPTION_KEY` protects all saved credentials at rest; the key is stable across re-deploys.
- **Postgres backend:** Workflow definitions, execution history, and user data persist in the central `svc-db-postgres`.
- **Instance-level MCP for Nod:** With `web-app-nod` on the same host, `services.n8n.instance_mcp` turns on n8n's own MCP server at `/mcp-server/http`, so Nod can build and run workflows over the container network. Without Nod the role does not touch the setting: n8n's default is off, and n8n keeps the server on after Nod has left the host until you turn it off under **Settings → Instance-level MCP**. Every caller needs the MCP access token of an n8n account and acts with the rights of that account. The first connection of Nod renews the token of the platform administrator, so an earlier one stops working. The server names its container address, so n8n's consent page does not work for clients outside.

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

## Sign-in Log

n8n prints one JSON line per sign-in attempt and per account change to stdout, with the visitor's address and the account, through the hook `files/javascript/signin_log.js`. An account with a second factor leaves the line `second-factor-asked` after the right password, which is no refusal. The container's log driver hands these lines to journald under the tag of the role, next to the plain text lines `files/javascript/hooks.js` prints for a sign-in through Keycloak.

## Developer Notes

Variant matrix: [variants.yml](./meta/variants.yml). Service flags and image pin: [services.yml](./meta/services.yml). Credentials declared in [secrets.yml](./meta/secrets.yml).

## Further Resources

- [n8n Official Website](https://n8n.io/)
- [n8n Docker Documentation](https://docs.n8n.io/hosting/installation/docker/)
- [n8n GitHub](https://github.com/n8n-io/n8n)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/1AL9uwstN6zyfFSu5FRHah)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/6L8SmCb7o4fd6pxP34uRsq)
