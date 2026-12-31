# Funkwhale

## Description

Dive into a world of rhythm and sound with [Funkwhale](https://www.funkwhale.audio/), an innovative self-hosted music sharing platform that celebrates creativity and community. Experience an energetic soundscape and seamless music streaming that amplifies your passion for tunes.

## Overview

This role deploys Funkwhale using Docker. It orchestrates multiple services (including the API, Frontend, Celery Worker, Celery Beat, and Typesense) integrating with centralized PostgreSQL and Redis services for a fully containerized music sharing experience.

## Features

- **Self-hosted Music Sharing:** Enjoy a secure and private platform to share and stream your favorite tunes.
- **Scalable Service Architecture:** Leverage the robust orchestration of multiple services to power your Funkwhale instance.
- **Centralized Data Management:** Benefit from integrated PostgreSQL and Redis, ensuring smooth and efficient operation.
- **Customizable Media Handling:** Configure media roots, static assets, and music directories tailored to your deployment.
- **User-Friendly Configuration:** Manage your instance effortlessly using environment variables and Docker Compose templates.
- **Local Icons:** The interface asks a public icon service for its icons, which the Content-Security-Policy blocks. The role publishes the icons it uses from `files/iconify` on the CDN and points the interface there, so no visitor contacts a third party. After an update of the image, add the icons a new version uses; [LICENSES.md](./files/iconify/LICENSES.md) names their sources.
- **Sign-in by Username or E-Mail:** The LDAP sign-in form accepts either one and leads to the same account. The directory is asked first, because every check of a local password takes Funkwhale seconds of its CPU limit.
- **Role Groups:** Every LDAP sign-in refreshes name and email from the directory and sets the account flags from the role groups: `administrator` grants superuser and staff, `moderator`, `librarian` and `settings-manager` grant the moderation, library and settings permission. A user outside a group loses its flag at the next sign-in. The settings module [templates/settings.py.j2](./templates/settings.py.j2) extends `config.settings.production`.

## Administration

Django serves its own administration with a password form under `/api/admin/`. With SSO on, the gate admits only the `administrator` group to that path ([`meta/services.yml`](./meta/services.yml), `restricted_locations`), so the form is not public.

The gate also covers `/login` and the endpoint its form posts to. An app that sends a user name and password straight to that endpoint is refused while SSO is on; it has to sign in over the browser.

## Biber coverage

No `biber:` assertion pins the application role that [`meta/rbac.yml`](./meta/rbac.yml) offers biber: none checks a role-scoped element or the absence of an admin-scoped one, so the scenarios prove the non-admin sign-in but not the role it maps to. A follow-up tightens them.

## Persona contract opt-outs

[`templates/playwright.env.j2`](./templates/playwright.env.j2) renders `PERSONA_BIBER_BLOCKED=true` and `PERSONA_ADMINISTRATOR_BLOCKED=true` in every matrix variant, because the shared persona helper cannot drive this role's sign-in in any of them. Three independent reasons, each sufficient on its own:

1. The oauth2 ACL in [`meta/services.yml`](./meta/services.yml) blacklists only `/login` and the endpoint its form posts to, `/api/v2/users/login`, and restricts `/api/admin`, and `sys-svc-proxy` renders a blacklist as *expose everything by default, then protect the listed paths*. The helper lands on `/`, which is public, so the proxy never intercepts it and the Keycloak round trip never starts.
2. Funkwhale renders its sign-in control as a bare `div`. The helper matches `getByRole("link"|"button")`, which cannot select it, so the in-app fallback misses as well.
3. Application-level authentication is Funkwhale's own LDAP form ([`templates/env.j2`](./templates/env.j2), `LDAP_ENABLED`), not OIDC. Even a completed Keycloak round trip at the proxy leaves the Funkwhale session anonymous, so no authenticated surface appears.

Earlier revisions gated these blocks on `services.sso.enabled`, which unblocked the personas in exactly the variant where the chain still does not work.

The journey itself is not dropped. [`tests/e2e/playwright/test-native-login.js`](./tests/e2e/playwright/test-native-login.js) drives both personas through Funkwhale's own chain: `/login`, the Keycloak round trip whenever the proxy gates that route, then Funkwhale's own sign-in form, an authenticated-surface assertion, and sign-out back to the anonymous state. It is skipped when `services.ldap.enabled` is false, because no persona holds a Funkwhale account in that variant. The `guest` persona and the baseline assertions run unconditionally.
