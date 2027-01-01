# Baserow

## Description

Empower your data management with Baserow, an innovative platform that makes building and managing databases both fun and efficient. Enjoy a dynamic interface, seamless collaboration, and energetic tools that supercharge your workflow.

## Overview

This role deploys Baserow using Docker Compose, integrating key components such as PostgreSQL for the database, Redis for caching, and NGINX for secure domain management and certificate handling. It is designed to offer a robust, scalable solution for running your own Baserow instance in a containerized environment.

## Features

- **Intuitive Database Management:** Easily build, manage, and interact with your databases through a user-friendly interface.
- **Seamless Collaboration:** Collaborate in real time with team members, ensuring smooth data sharing and project management.
- **Dynamic Customization:** Adapt workflows and database structures to suit your specific needs.
- **Scalable Architecture:** Efficiently handle increasing workloads while maintaining high performance.
- **Robust API Integration:** Leverage a comprehensive API to extend functionalities and integrate with other systems.
- **MCP Server:** Serve four read-only Baserow tools to AI clients through a bearer-guarded adapter sidecar that fronts the native SSE endpoint.
- **No root under Kubernetes:** Every process of the container, its web server included, runs as the user of the image, and the pod counts as ready only when Baserow answers through that web server. Kubernetes is not enabled for this role yet.
- **Restricted access:** The oauth2-proxy admits only members of the `administrator` and `user` role groups.
- **Role mapping:** Every SSO login sets `is_staff` and `is_superuser` from membership of the `administrator` role group, promoting and demoting alike; the bootstrap administrator is never changed.
- **Profile Sync:** The gate forwards the Keycloak name and locale (`sso.oauth2.claim_headers`), and every SSO login writes them onto the Baserow name and, when Baserow offers it, the interface language.

## Further Resources

- [Baserow Homepage](https://baserow.io/)
- [Enable Single Sign-On (SSO)](https://baserow.io/user-docs/enable-single-sign-on-sso)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/Qr2HLJfTFq9rEMs9HeKE2w)

## SSO

The official Baserow SSO feature is Enterprise-only. This role instead gates the
community image with the shared Keycloak oauth2-proxy and installs a small
trusted-header bridge in the Baserow backend. The bridge trusts the identity
headers injected by nginx after oauth2-proxy authentication and converts them
into native Baserow JWT refresh/access tokens for the frontend.

Staff flags follow `PROXY_HEADER_SSO_ADMIN_GROUP` on every login, except for the
account whose email is `PROXY_HEADER_SSO_BOOTSTRAP_ADMIN_EMAIL`.

While the gate is on, Baserow's own sign-up is closed, for invited people too.
A deploy links an older account to the person with the same verified address only
when the account holds no password; it names every account it left alone.
An administrator deletes such an account or gives it another address in Baserow
before its person can sign in through the gate.
A later deploy without the gate does not open the sign-up again; an administrator
does that in Baserow's settings.

Directory-backed identities are handled before they reach this role: Keycloak
can federate external user stores and then expose the result to Baserow via OIDC.

## Addons

Role-level extensions are declared in `meta/addons/`, one file per addon:

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| `openid_connect` | `plugin` | off, commercial tier | `sso` → `web-app-keycloak` |

Baserow's native `openid_connect` auth provider belongs to the bundled enterprise
plugin and refuses to register without a paid Baserow Enterprise licence, so the
addon ships declared and off and the oauth2-proxy front door above stays the
supported SSO path. An operator holding that licence switches the addon on;
[tests/e2e/playwright/addons/openid_connect.spec.js](./tests/e2e/playwright/addons/openid_connect.spec.js)
then asserts the provider is registered and offered on the login page.

## Bootstrap Admin (Django Superuser)

This role can optionally bootstrap a Django superuser inside the Baserow container (useful for initial setup and automation).

- The user is created idempotently (safe to run multiple times).
- The password is passed via environment variables (robust with special characters).
- Note: Django superuser enables access to `/admin`. Workspace permissions inside Baserow still need to be configured in Baserow UI/API.

Configuration is controlled via `applications.<app>.bootstrap_admin.*`:

- `enabled` (bool)
- `username`
- `email`
- `password` (should come from vault/credentials)

## MCP Server

Baserow ships a native MCP server in the OSS backend, mounted on the ASGI root
ahead of Django. Clients do not reach it. The role runs it as the *upstream* of
a [`svc-ai-mcp-adapter`](../svc-ai-mcp-adapter/README.md) sidecar
(`classification: adapter_server`), and the sidecar is the only MCP surface a
consumer is given.

The reason is the endpoint's own shape: Baserow's `MCPEndpoint` carries no
scope column, so the endpoint key grants every tool the backend implements —
including the three write tools — with no way to narrow it. The adapter is what
narrows it, by serving four read tools and refusing every other name.

### Topology

```
consumer ──Bearer──> baserowmcp (adapter) ──endpoint-key in URL──> baserow:80/mcp
```

| Property | Value |
| --- | --- |
| Client transport | `streamable_http` at `http://baserowmcp:<http>/mcp` |
| Client auth | `Authorization: Bearer <credentials.mcp_bearer>` |
| Upstream transport | HTTP+SSE (`adapter.upstream_transport: sse`) |
| Upstream stream | `GET http://baserow:80/mcp/<endpoint-key>/sse` |
| Upstream messages | `POST http://baserow:80/mcp/messages/?session_id=<id>` |

The SSE session travels through the shared Redis channel layer, so the stream
and the message POST may land on different replicas.

### Auth

Two credentials, in two directions.

Client to adapter: `credentials.mcp_bearer`, owned by `mcp-web-app-baserow`.
The adapter refuses any request that does not present it, so a caller on the
container network is no longer implicitly trusted.

Adapter to Baserow: the endpoint key, which Baserow reads from the URL *path*,
not from a header. It reaches the sidecar as `ADAPTER_UPSTREAM_PATH_KEY` and is
spliced in by `policy.upstream_url()`, so it never enters the rendered contract
the sidecar advertises. The key is generated as `credentials.mcp_endpoint_key`
(32 hex characters, matching the `varchar(32)` column). An unknown key answers
`401 Endpoint not found.`.

[`tasks/utils/mcp.yml`](./tasks/utils/mcp.yml) creates a dedicated non-superuser
owner (`mcp@<canonical-domain>`, unusable password) plus its own workspace, and
binds the endpoint to that pair.

### Tools

Served: `get_table_schema`, `list_databases`, `list_table_rows`, `list_tables`.

Refused: the ten remaining tools Baserow 2.3.3 implements, listed under
`tools.upstream_serves`. Three of them (`create_rows`, `update_rows`,
`delete_rows`) are live upstream — the image carries no env var, setting or UI
toggle that removes them, so `mutating_tools_enabled: false` is enforced by the
adapter and by nothing in Baserow. The other seven are shipped disabled
upstream and are listed so a version bump that enables one shows up as contract
drift rather than as a silently widened surface.

The four served schemas are pinned in
[`files/mcp/tools.json`](./files/mcp/tools.json) and hashed into
`tools.schema_sha256`; the adapter refuses to start when the two disagree.

### Authorization subject

`auth_subject: service_account`. A call arrives at Baserow as the endpoint owner
regardless of who asked the client, and reaches only the one workspace that
account owns. That is the second bound under the adapter's allowlist, not a
substitute for it.

### Default state

Off. `mcp.enabled` is true only while an MCP client role is part of the
deployment.

### How to disable

Remove the MCP client role, or pin `mcp.enabled: false` for this role in the
inventory. The endpoint is then not provisioned, the sidecar is not deployed,
and `BASEROW_EXTRA_PUBLIC_URLS` drops the MCP origin, so the image's Caddy layer
stops routing `/mcp/*`.

## Networks

Baserow's web frontend sends every API call to its one `PUBLIC_BACKEND_URL` and marks its `jwt_token` cookie `Secure` from its one public URL, so a session cannot live on the onion sibling. `meta/networks.yml` therefore opts into `reachability.handover`: the onion vhost in [proxy.conf.j2](templates/proxy.conf.j2) answers `/` with a redirect to the same path on the canonical clearnet URL.

Baserow's Caddy layer answers only the hosts named in `BASEROW_PUBLIC_URL` and `BASEROW_EXTRA_PUBLIC_URLS`; any other host is treated as a published builder domain and gets `404`. The role lists every network sibling of the canonical URL in `BASEROW_EXTRA_PUBLIC_URLS`, so the onion vhost's `/healthz/ready` probe still reaches the backend.

## Security: SECRET_KEY

Baserow requires Django `SECRET_KEY` for correct backend operation (e.g., JWT, sessions).
This role reads it from `credentials.secret_key` and writes it into the container environment file.

## Persona contract opt-outs

The Playwright `biber` persona is blocked permanently. `meta/services.yml` restricts `sso.oauth2.allowed_groups` to the `web-app-baserow` administrator and user RBAC groups, and the persona holds neither, so it is rejected by the oauth2-proxy before Baserow renders. [tests/e2e/playwright/test-rbac.js](./tests/e2e/playwright/test-rbac.js) asserts that denial and drives biber through Baserow after adding it to the user group.

The `administrator` persona is blocked only while SSO is off. In that configuration `PROXY_HEADER_SSO` is false, so the trusted-header bridge is inactive and the sole account is the Django superuser bootstrapped by `tasks/01_manager_ops.yml` via `files/bootstrap_admin.py`, whose identifier is the ORM `username` rather than the e-mail Baserow's own sign-in form asks for. With SSO enabled the header bridge supplies the session and the persona runs.
