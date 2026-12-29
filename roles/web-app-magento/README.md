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
- Mail relayed through the platform mail provider: [`files/php/smtp.php`](./files/php/smtp.php) sets Magento's SMTP transport (`system/smtp/*`) and every store email identity from the `email` lookup, and withdraws both when no provider is deployed

## Features

- **Modern search:** OpenSearch out of the box (single-node).
- **Memory-map floor:** the bundled OpenSearch gets `vm.max_map_count: 262144` (`MAGENTO_SYSCTL_PARAMETERS`) through [sys-sysctl](../sys-sysctl/), persisted in `/etc/sysctl.d/99-magento.conf`; the key is host-global, so it is skipped inside a container.
- **Flexible DB:** Use platform's central MariaDB or app-local DB.
- **Optional Redis:** Toggle cache/session backend.
- **Proxy-aware:** Exposes HTTP on localhost, picked up by front proxy role.
- **Automation-friendly:** Admin user seeded from inventory variables.
- **Admin Accounts from the Administrator Group:** [`files/php/rbac/reconcile_admin_users.php`](./files/php/rbac/reconcile_admin_users.php) activates the Magento admin accounts of the `administrator` group members and deactivates every other admin account; the platform administrator stays untouched. [`tasks/04_rbac.yml`](./tasks/04_rbac.yml) registers it as an RBAC hook of [sys-ctl-mtn-rbac-sync](../sys-ctl-mtn-rbac-sync/), which runs it in the PHP container at every deploy and on its timer.
- **Administrator of an Earlier Release:** when the declared administrator is missing, [`files/php/create_missing_administrator.php`](./files/php/create_missing_administrator.php) creates it with the role of the account `services.magento.former_administrator` names (`administrator` by default) and gives that account a random password. The former account stays with its name, address and role, and is active only as a member of the `administrator` group; delete it when nobody needs it. [Upgrade.md](./Upgrade.md) says what to do before the update. An installation that used another login needs that login in `services.magento.former_administrator`, or the deploy stops and says so.
- **Admin Backend Gate:** with SSO the gate admits every realm user to the storefront, while `sso.oauth2.restricted_locations` in [`meta/services.yml`](./meta/services.yml) admits only members of the `administrator` group to the backend path `services.magento.backend_frontname`.

## Further Resources

- [Magento Open Source](https://magento.com/)
- [Adobe Commerce DevDocs](https://developer.adobe.com/commerce/)
- [OpenSearch](https://opensearch.org/)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/YbKuHVMT2xun44T8Y5ivxF)

## Single sign-on exception

Magento Open Source ships neither an OIDC client nor an LDAP adapter. The modules of `magento/product-community-edition` 2.4.9, the version [`meta/services.yml`](./meta/services.yml) installs, authenticate admins against Magento's own `admin_user` table and customers against its customer accounts. The only external sign-in in the edition, `Magento_AdminAdobeIms`, accepts Adobe IDs from Adobe's Identity Management Service and cannot point at another identity provider. OIDC or LDAP sign-in exists only as third-party Marketplace extensions, which this role does not install.

So the role cannot wire Magento itself to [web-app-keycloak](../web-app-keycloak/) or [svc-db-openldap](../svc-db-openldap/). Instead `services.sso.flavor: oauth2` puts an oauth2-proxy in front of the whole vhost: nobody reaches the storefront or the admin without a Keycloak session, and universal logout ends that session. Magento's own admin sign-in stays behind the proxy as a second gate.

## Persona contract opt-outs

[`tasks/01_setup.yml`](./tasks/01_setup.yml) seeds only the administrator into Magento's admin table (`bin/magento setup:install --admin-user`, credentials from [`templates/env.j2`](./templates/env.j2)); `biber` reaches the backend solely through the oauth2-proxy declared in [`meta/services.yml`](./meta/services.yml). In the `services.sso.enabled: false` matrix variants that proxy is absent and `biber` has no native account, so [`templates/playwright.env.j2`](./templates/playwright.env.j2) renders `PERSONA_BIBER_BLOCKED=true`. The `administrator` persona keeps its native login via `ADMIN_NATIVE_PASSWORD` and runs in every variant.
