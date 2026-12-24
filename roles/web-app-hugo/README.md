# Hugo

## Description

[Hugo](https://gohugo.io/) is a fast, single-binary static site generator written in Go. This role builds a Hugo site from any upstream Git repository (default: [gohugoio/hugoDocs](https://github.com/gohugoio/hugoDocs)) at image-build time and serves the rendered HTML/CSS/JS via nginx. There is no database, no application server, and no dynamic backend at runtime.

## Overview

The role uses a multi-stage Dockerfile:

1. **Builder stage:** pinned `ghcr.io/gohugoio/hugo:v<version>` (the official extended Hugo image) clones the configured content repository and runs `hugo --minify -e <env> -b <baseURL>` to render the site to `/public`.
2. **Serve stage:** pinned `nginx:<version>-alpine` ships the rendered `/public` from the builder stage as `/usr/share/nginx/html`.

`compose build` re-bakes the static output whenever the cloned content changes, so deploys are content-driven without any runtime build step.

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.

## Configuration

The default configuration in `meta/services.yml` builds the Hugo documentation from `https://github.com/gohugoio/hugoDocs.git` at the tag pinned as `services.hugo.source_version`. Every build empties the Google Analytics ID of the source, so no page loads its tag.

To host your own Hugo site, override `services.hugo.source_repository` and `services.hugo.source_version` in your inventory. Example:

```yaml
applications:
  web-app-hugo:
    services:
      hugo:
        source_repository: https://git.example.com/your-org/your-hugo-site.git
        source_version:    v1.0.0
```

The theme MUST be bundled with the source repository (either checked in under `themes/` or referenced as a Hugo Module via `go.mod`). V1 does not support a separate theme override.

## Scope

V1 supports **exactly one canonical domain** per role deploy. The stack guard [tasks/utils/stack/guard.yml](./tasks/utils/stack/guard.yml) asserts this before the vhost renders and before the backend. Multi-canonical-domain support (multiple Hugo sites in one role) is a follow-up.

## Further Resources

- [Hugo official site](https://gohugo.io/)
- [Hugo documentation source: gohugoio/hugoDocs](https://github.com/gohugoio/hugoDocs)
- [Official Hugo container image](https://github.com/gohugoio/hugo/pkgs/container/hugo)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/3XUrh5156aYeHdLP8pFZus)

## Persona contract opt-outs

The shared `biber` and `administrator` persona journeys are opted out via `PERSONA_BIBER_BLOCKED` / `PERSONA_ADMINISTRATOR_BLOCKED` in `templates/playwright.env.j2`.
web-app-hugo serves a statically built site: `services.sso` is hard-disabled in `meta/services.yml`, the container is a Hugo build baked into nginx (`templates/compose.yml.j2`), and the Playwright env file renders no `ADMIN_*` / `BIBER_*` credentials.
There is no session, no admin surface and no logout control to drive, so the `guest` persona plus the reachability, CSP and rendered-HTML assertions are the complete contract for this role.
