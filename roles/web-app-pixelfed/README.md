# Pixelfed

## Description

Pixelfed is a decentralized image-sharing platform that champions creativity and privacy. It offers a secure, community-driven alternative to centralized social networks by enabling federated communication and seamless content sharing through a modern web interface.

## Overview

This Docker Compose deployment automates the installation and operation of a Pixelfed instance.

## Features

- **Decentralized Content Sharing:** Empower users to share photos and visual content across an interoperable, federated network with enhanced privacy controls.
- **Modern, Responsive Web Interface:** Access an intuitive and adaptive UI for effortless browsing, administration, and content management.
- **Robust Scalability & Performance:** Leverage integrated Redis caching and a reliable database (MariaDB or PostgreSQL) for smooth scaling and high performance.
- **Flexible Configuration:** Customize cache sizes, domain settings, and authentication options via environment variables and templated configuration files.
- **Maintenance & Administration Tools:** Built-in CLI and web-app-based tools to clear caches, manage the database, and monitor application health.
- **Single Sign-On (SSO) / OpenID Connect (OIDC):** Seamless integration with external identity providers for centralized authentication.

## Access Log

The image serves through FrankenPHP (Caddy), which writes one JSON access record per request to stdout. Caddy redacts `Cookie`, `Set-Cookie` and `Authorization` on its own, but it keeps the query string, the token path segments and the `Referer`, so a reset link or an API token would reach every log consumer. [files/caddy/access-log.caddyfile](./files/caddy/access-log.caddyfile) filters the record before it is written:

- It replaces the value of every `access_token`, `authorization`, `code`, `token` and `signature` query parameter with `REDACTED`, repeated ones included, and keeps the parameter names, so the record still shows which secret a request carried.
- It also replaces the value of every query parameter whose name contains any percent-encoded unreserved character (RFC 3986: a letter, a digit, `-`, `.`, `_` or `~`), such as `%61uthorization` or `access%5Ftoken`, because the application decodes the name to a secret one while the raw URI hides it from the patterns above.
- It replaces the token segment of `/password/reset/{token}`, `/i/confirm-email/{userToken}/{randomToken}`, `/auth/pci/{id}/{code}` and `/auth/invite/a/{code}` with `REDACTED`.
- It deletes the `Referer` request header, which carries those URLs from the previous page.

Method, the rest of the path, status and `User-Agent` stay, so the record still tells what was requested and by which client. A percent-encoded token path such as `/password/%72eset/{token}` is not blanked: Pixelfed's links and browsers never percent-encode ASCII letters in a path, so only a hand-crafted request carries one, and whoever crafts it already holds the token. The role mounts the filter as the image's log format `infinito` and selects it with `CADDY_LOG_FORMAT` in [templates/env.j2](./templates/env.j2).

## Further Resources

- [Official Pixelfed website](https://pixelfed.org/)
- [Pixelfed GitHub repository](https://github.com/pixelfed/pixelfed)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/NZHqJBSryezaKba1jskYaZ)

## Persona contract opt-outs

The shared `biber` and `administrator` persona helpers are declared blocked in [templates/playwright.env.j2](./templates/playwright.env.j2). Pixelfed's login id is the account e-mail rather than the Keycloak username, and the artisan-bootstrapped administrator name is reserved, so pixelfed's first-time OIDC registration cannot mint it either. `biber` additionally needs his Keycloak e-mail rewritten to a resolvable domain through the Keycloak admin API before the first OIDC login, because pixelfed's `dns,spoof` validator rejects `.example` addresses. Both setups live in [files/playwright/_shared.js](./files/playwright/_shared.js) and drive the dedicated login specs in `files/playwright/`.
