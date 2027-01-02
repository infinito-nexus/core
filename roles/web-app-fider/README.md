# Fider

## Description

[Fider](https://getfider.com/) is an open-source community feedback and voting platform that allows teams to collect, prioritize, and track feature requests and ideas.

## Overview

This role deploys Fider as part of the Infinito.Nexus stack using a single Docker Compose container backed by PostgreSQL. It configures SSO via Keycloak automatically on first deploy, optional email notifications via Mailu, and HTTPS via NGINX reverse proxy.

The setup tasks handle the full first-deploy bootstrap automatically. Steps 1 to 3 run on every deploy, with or without SSO; step 4 runs only when `services.sso.enabled` is `true`:

1. **Tenant bootstrap:** calls Fider's `POST /_api/tenants` API to create the initial tenant.
2. **Admin user creation:** inserts the admin user directly into the `users` table, bypassing email verification. Idempotent via `WHERE NOT EXISTS`.
3. **Tenant activation:** sets `status=1` on the tenant row so Fider serves the public page.
4. **OIDC provider:** inserts the Keycloak provider into `oauth_providers`. Idempotent via `ON CONFLICT (tenant_id, provider) DO UPDATE`.

When a user logs in via Keycloak for the first time, Fider matches their email to the existing admin user and links the OIDC provider automatically. To enable SSO, set `services.sso.enabled: true` (the default) and ensure `OIDC.CLIENT.SECRET` is configured.

## Features

- **Single-container deployment** via Docker Compose.
- **PostgreSQL database:** all data including attachments stored in the database, no extra volumes needed.
- **SSO via Keycloak:** configured automatically on first deploy; name and email of a new account come from the `name` and `email` claims.
- **Role Groups:** [files/sql/reconcile-roles.sql](./files/sql/reconcile-roles.sql) creates the accounts of the `administrator` and `collaborator` role group members that have none yet and sets the role of every account to administrator, collaborator or visitor from its groups. It runs through `psql` in the database container as an RBAC hook of [sys-ctl-mtn-rbac-sync](../sys-ctl-mtn-rbac-sync/) at every deploy and on its timer, so a group change reaches Fider within one timer interval. The platform administrator keeps its role.
- **Login methods:** `services.fider.login.method` declares `sso` and `native`; Fider has no password form, LDAP or second factor of its own, and its email code sign-in is its local sign-in. `sso` sets the `status` of the Keycloak row in `oauth_providers` (`2` lists "Continue with … SSO" on the sign-in modal, `1` hides it, [files/sql/configure-oidc-provider.sql](./files/sql/configure-oidc-provider.sql)). `native` sets the tenant setting `is_email_auth_allowed` ([files/sql/email-auth.sql](./files/sql/email-auth.sql)), which shows or removes the email code form: without SSO every account signs in by email code, with SSO the form is gone.
- **Break-glass path:** with `is_email_auth_allowed` off, Fider keeps an administrator bypass on the sign-in modal ("If you have an administrator account … click here"): it reveals the email form, and Fider sends a sign-in code only to an account with the administrator role, so the platform administrator signs in with the code from its mailbox while Keycloak is unavailable.
- **Legal links:** while [web-svc-legal](../web-svc-legal/) is deployed, `LEGAL_TERMS_URL` and `LEGAL_PRIVACY_URL` make the sign-in, sign-up and feedback forms link the generated pages, and the proxy answers `/terms` and `/privacy` in the visitor's network. The welcome column of the start page takes the same links, because Fider shows none there.
- **Email notifications** via Mailu (optional).
- **HTTPS** enforced via NGINX reverse proxy.

## Configuration

Key settings in `meta/services.yml` and `meta/server.yml`:

| Key | Default | Description |
|-----|---------|-------------|
| `services.sso.enabled` | `true` | Automate Keycloak OIDC setup |
| `services.postgres.enabled` | `true` | Enable PostgreSQL for Fider |
| `services.postgres.shared` | `true` | Reuse the shared PostgreSQL provider |
| `services.fider.version` | `v0.39.0` | Docker image tag |
| `domains.canonical` | `fider.{{ DOMAIN_PRIMARY }}` | Public domain |
| `server.status_codes.default` | `[200, 301, 302, 405]` | Expected HTTP codes for health check (405 because Fider returns 405 on HEAD requests to `/`) |

## Biber coverage

No `biber:` assertion pins the application role that [`meta/rbac.yml`](./meta/rbac.yml) offers biber: none checks a role-scoped element or the absence of an admin-scoped one, so the scenarios prove the non-admin sign-in but not the role it maps to. A follow-up tightens them.

## Further Resources

- [Fider GitHub](https://github.com/getfider/fider)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/GBZy3tjQUB7Uw6JtAmpeQR)

## Persona contract opt-outs

The shared `biber` and `administrator` persona journeys are opted out via `PERSONA_BIBER_BLOCKED` / `PERSONA_ADMINISTRATOR_BLOCKED` in `templates/playwright.env.j2`.
Fider's SSO entry is a two-step modal: the header "Sign in" button only opens the provider dialog, and a second click on "Continue with … SSO" performs the Keycloak redirect, whereas the shared helper clicks exactly once and never reaches the IdP.
Both journeys are covered end-to-end by this role's own `fider: admin sso login` and `fider: biber sso login as regular user` scenarios in `tests/e2e/playwright/playwright.spec.js`; the opt-out lapses once the shared helper learns Fider's modal.
