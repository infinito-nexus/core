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

Pixelfed opts into Wazuh (`services.wazuh` in [meta/services.yml](./meta/services.yml), rule block `101000`). Every container of the stack, the local Redis and MariaDB sidecars included, logs to journald with the tag `pixelfed`. Apache's access log goes to stdout, and Apache's error log and Laravel (`LOG_CHANNEL=stderr`) go to stderr. Logins, password resets and admin actions are written only to Pixelfed's database (`account_logs`, `mod_logs`), so the rules in [files/wazuh/rules.xml](./files/wazuh/rules.xml) read them from the access log by method, path and status. A failed and a successful login both answer `POST /login` with 302, so `101010` is a login attempt, and brute force is the frequency rule `101011`.

**Opting into Wazuh logs client IP addresses.** The upstream image removes IP logging on purpose (`0001-remove-IP-logging.patch`). Only while `services.wazuh.enabled` is true does the role render the vhost in [templates/apache-vhost.conf.j2](./templates/apache-vhost.conf.j2) and mount it over the image's `000-default.conf`, because the brute-force rule `101011` and the API abuse rules count requests per client address and cannot work without it. With `services.wazuh.enabled: false` the role neither renders nor mounts the vhost, and Pixelfed's Apache configuration is the image's own, without IP logging. A deployment that turns Wazuh off after it was on keeps the rendered `apache-vhost.conf` in the instance directory, unmounted and unused.

The Wazuh vhost:

- The access log keeps the path without the query string and drops the Referer, and the token routes `/password/reset/{token}` and `/i/confirm-email/...` are not logged at all. The error log format drops the Referer, which Apache appends by default.
- `mod_remoteip` takes the client address from `X-Real-IP`, which the front proxy overwrites with its own peer address, and trusts it only from the gateway of Pixelfed's network (`lookup('subnet_gateway')`).

Residual risks:

- Any process on the host that reaches the published port is trusted as the proxy, because it connects from the same gateway address.
- In the Tor variant every client is the Tor container, so the access log shows one address for everyone and the brute-force rule counts all clients together.
- In swarm mode requests arrive through the overlay network instead of the gateway, so the access log shows the proxy's address.

## Further Resources

- [Official Pixelfed website](https://pixelfed.org/)
- [Pixelfed GitHub repository](https://github.com/pixelfed/pixelfed)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/NZHqJBSryezaKba1jskYaZ)

## Persona contract opt-outs

The shared `biber` and `administrator` persona helpers are declared blocked in [templates/playwright.env.j2](./templates/playwright.env.j2). Pixelfed's login id is the account e-mail rather than the Keycloak username, and the artisan-bootstrapped administrator name is reserved, so pixelfed's first-time OIDC registration cannot mint it either. `biber` additionally needs his Keycloak e-mail rewritten to a resolvable domain through the Keycloak admin API before the first OIDC login, because pixelfed's `dns,spoof` validator rejects `.example` addresses. Both setups live in [files/playwright/_shared.js](./files/playwright/_shared.js) and drive the dedicated login specs in `files/playwright/`.
