# Magento

## Description

**Magento (Adobe Commerce Open Source)** is a powerful, extensible e-commerce platform built with PHP. It supports multi-store setups, advanced catalog management, promotions, checkout flows, and a rich extension ecosystem.

## Overview

This role deploys **Magento 2** via Docker Compose. It is aligned with the Infinito.Nexus stack patterns:

- Reverse-proxy integration (front proxy handled by platform roles)
- Optional **central database** (MariaDB) or app-local DB
- **OpenSearch** for catalog search (required by Magento 2.4+)
- Optional **Redis** cache/session (can be toggled)
- Health checks, volumes, and environment templating
- SMTP wired via platform's `SYSTEM_EMAIL` settings

## Features

- **Modern search:** OpenSearch out of the box (single-node).
- **Flexible DB:** Use platform's central MariaDB or app-local DB.
- **Optional Redis:** Toggle cache/session backend.
- **Proxy-aware:** Exposes HTTP on localhost, picked up by front proxy role.
- **Automation-friendly:** Admin user seeded from inventory variables.

## Further Resources

- [Magento Open Source](https://magento.com/)
- [Adobe Commerce DevDocs](https://developer.adobe.com/commerce/)
- [OpenSearch](https://opensearch.org/)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/YbKuHVMT2xun44T8Y5ivxF)

## Composer advisory waivers

`MAGENTO_COMPOSER_ADVISORY_WAIVERS` in [`vars/main.yml`](./vars/main.yml) is the only place that waives a Packagist security advisory. Each entry names the advisory ID, the package and a constraint that admits only patched releases. The setup writes every ID into `policy.advisories.ignore-id` and requires every constraint at the root, so a waiver never exists without its pin.

- `PKSA-xn7j-m1zk-v6f1` ([GHSA-322h-373j-vqfm](https://github.com/laminas/laminas-filter/security/advisories/GHSA-322h-373j-vqfm)) with `laminas/laminas-filter ^<laminas_filter_version>`. The version lives in `services.magento.laminas_filter_version` of [`meta/services.yml`](./meta/services.yml), where the updater follows the laminas-filter 2.x tags. laminas lists 2.43.1 as patched, but Packagist records the affected range as `<=3.3.0|3.4.0|3.5.0`, which blocks every release Magento 2.4.9's `^2.33` admits. Drop the entry once the [Packagist advisory](https://packagist.org/api/security-advisories/?packages%5B%5D=laminas/laminas-filter) lists 2.43.1 outside its affected range.

## Persona contract opt-outs

[`tasks/01_setup.yml`](./tasks/01_setup.yml) seeds only the administrator into Magento's admin table (`bin/magento setup:install --admin-user`, credentials from [`templates/env.j2`](./templates/env.j2)); `biber` reaches the backend solely through the oauth2-proxy declared in [`meta/services.yml`](./meta/services.yml). In the `services.sso.enabled: false` matrix variants that proxy is absent and `biber` has no native account, so [`templates/playwright.env.j2`](./templates/playwright.env.j2) renders `PERSONA_BIBER_BLOCKED=true`. The `administrator` persona keeps its native login via `ADMIN_NATIVE_PASSWORD` and runs in every variant.
