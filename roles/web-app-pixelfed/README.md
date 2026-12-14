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

## Security Logging

Pixelfed opts into Wazuh with rules (`services.wazuh` in [meta/services.yml](./meta/services.yml), rule block `101000`, an HTTP canary, and the secret probes of the Wazuh CLI test in [files/wazuh/secret_probes.yml](./files/wazuh/secret_probes.yml)); the opt-in follows `web-app-wazuh` into the inventory like every shared service. Every container of the stack, the local Redis and MariaDB sidecars included, logs to journald with the tag `web-app-pixelfed`, as every app does. The image serves through FrankenPHP (Caddy), which writes one JSON access record per request to stdout, and Laravel (`LOG_CHANNEL=stderr`) writes to stderr. Logins, password resets and admin actions are written only to Pixelfed's database (`account_logs`, `mod_logs`), so the rules in [files/wazuh/rules.xml](./files/wazuh/rules.xml) read them from the access record's `request.method`, `request.uri` and `status`. A failed and a successful login both answer `POST /login` with 302, so `101010` is a login attempt, and brute force is the frequency rule `101011`. A denied API request, `101041`, is level 1, not 0: Wazuh keeps no level-0 match for `if_matched_sid`, so the frequency rule `101042` would never fire, and level 1 stays below the alert threshold.

The "Access Log" section describes the filter that replaces tokens with `REDACTED` and deletes the `Referer` in the access record before Wazuh reads it. `LOG_CHANNEL=stderr` routes Laravel to journald as well, but no live Laravel line has been seen yet, so the Laravel decoder is proven only by its samples.

`TRUSTED_PROXY=local` makes `request.client_ip` the client the front proxy names in `X-Forwarded-For`. In the Tor variant that is the Tor container for every visitor, so `101011` and `101042` count all onion clients together.

## Further Resources

- [Official Pixelfed website](https://pixelfed.org/)
- [Pixelfed GitHub repository](https://github.com/pixelfed/pixelfed)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/NZHqJBSryezaKba1jskYaZ)

## Persona contract opt-outs

The shared `biber` and `administrator` persona helpers are declared blocked in [templates/playwright.env.j2](./templates/playwright.env.j2). Pixelfed's login id is the account e-mail rather than the Keycloak username, and the artisan-bootstrapped administrator name is reserved, so pixelfed's first-time OIDC registration cannot mint it either. `biber` additionally needs his Keycloak e-mail rewritten to a resolvable domain through the Keycloak admin API before the first OIDC login, because pixelfed's `dns,spoof` validator rejects `.example` addresses. Both setups live in [files/playwright/_shared.js](./files/playwright/_shared.js) and drive the dedicated login specs in `files/playwright/`.
